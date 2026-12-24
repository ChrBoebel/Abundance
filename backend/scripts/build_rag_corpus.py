"""Build a local abstract corpus for retrieval from the pinned OpenAlex files."""

import argparse
import hashlib
import html
import json
import logging
import os
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

if TYPE_CHECKING or __package__:
    from scripts import extend_snapshot as snapshot
    from scripts import ingest_openalex as api
else:
    import extend_snapshot as snapshot
    import ingest_openalex as api

REPORT = Path(__file__).resolve().parents[2] / "docs/quality/rag-corpus.json"
LICENSE = "cc-by"
NOTE = (
    "The import runs locally and makes no network requests. The result is ignored by Git, "
    "never activated by default and not distributed with the project. Before configuring it "
    "for use with an external model provider, operators must review the terms that apply to "
    "that use. The license field repeats OpenAlex metadata and is not a rights clearance."
)
MIN_WORDS, MIN_CHARS, MAX_CHARS, MIN_SENTENCES = 80, 400, 8000, 3
PERIODS = ((1800, 2009), (2010, 2019), (2020, 2023), (2024, 2026))

# Each gate narrows the previous one, so the report can show the whole funnel.
GATES = (
    (
        "article_or_review",
        "type IN ('article', 'review') AND is_retracted IS FALSE AND is_paratext IS FALSE AND is_xpac IS FALSE",
    ),
    ("abstract_index", "abstract_inverted_index IS NOT NULL"),
    (
        "cc_by_published_oa",
        "primary_location.is_oa AND primary_location.license = 'cc-by'"
        " AND primary_location.version = 'publishedVersion'",
    ),
    (
        "journal_crossref",
        "primary_location.source.type = 'journal' AND primary_location.provenance = 'crossref'",
    ),
    ("english_label", "language = 'en'"),
)
COLUMNS = """
SELECT id, doi, primary_location.doi AS location_doi,
       primary_location.landing_page_url AS landing_url, authors_count, type,
       list_distinct(list_transform(
           list_filter(locations, x -> x.version = 'publishedVersion'
                       AND x.license IS NOT NULL AND x.license <> 'other-oa'),
           x -> x.license)) AS published_licenses,
       abstract_inverted_index AS abstract
"""

CATALOG_ID = re.compile(rb'\{"id":\s*"(W\d+)"')
STOPWORDS = frozenset(
    "the of and to in a is that for with was were by on as are from this be which"
    " an at or it we our their has have been not these can".split()
)
TAG = re.compile(
    r"</?(?:jats:|mml:)?(?:p|i|b|u|sub|sup|em|strong|br|span|div|sec|title|italic|bold"
    r"|sc|math|mi|mo|mn|mrow|msub|msup|msubsup|mtext|inline-formula|tex-math"
    r"|alternatives|ext-link|list|list-item|a|abstract)(?:\s[^<>]*)?/?>",
    re.I,
)
INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
HEADING = re.compile(r"^(?i:abstract|summary)(?:\s*[.:\-–—]+\s*|\s+(?=[A-Z0-9]))(?=\S)")
KEYWORDS = re.compile(
    r"\s*\b(?:key ?words?(?: and phrases)?|index terms)\s*[:：—–-]", re.I
)
GRAPHICAL = re.compile(r"\s*\bgraphical abstract\.?$", re.I)
GLUED = re.compile(r"(?<=[a-z]{3}[.!?])(?=[A-Z][a-z]{2})")
ENDING = re.compile(r"[.!?][)\]\"'”’]*$")
SENTENCE = re.compile(r"(?<=[.!?])\s+")
COMMAND = re.compile(r"\\[A-Za-z]+")
WORD = re.compile(r"[^\W\d_]+")
NOTICE = re.compile(
    r"^\W*(?:retract|withdraw|erratum|corrigend|addendum|correction\b|editorial\b"
    r"|expression of concern|(?:comment|commentary|reply|response) (?:on|to)\b)"
    r"|\[(?:retracted|withdrawn)|retraction (?:notice|of)\b",
    re.I,
)
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
# The first matching defect names the rejection in the aggregate report.
DEFECTS = (
    (
        "corrupt_characters",
        re.compile(
            "[\x00-\x08\x0b-\x1f\x7f-\x9f\ue000-\uf8ff\ufffd]|Ã[\x80-\xbf©±¼¶¤]|â€|Â[\xa0-\xbf ]|Â$"
        ),
    ),
    (
        "retraction_notice",
        re.compile(
            r"\bthis (?:article|paper) (?:has been|was|is) (?:retracted|withdrawn)",
            re.I,
        ),
    ),
    (
        "rights_notice",
        re.compile(
            r"©|all rights reserved|creative commons|copyright (?:\d{4}|\(c\)|by\b)|\(c\) \d{4}",
            re.I,
        ),
    ),
    (
        "truncated",
        re.compile(r"abstract truncated|(?:\.\.\.|…)\W*$|\[?read more\]?\W*$", re.I),
    ),
    ("incomplete_start", re.compile(r"^[,;:.)\]]")),
    (
        "page_furniture",
        re.compile(
            r"^//|\S@\S+\.\w|how to cite|please cite|download ms powerpoint|image download"
            r"|google scholar\W*$|abstract (?:is )?not available|\bno abstract\b"
            r"|\b(?:published|received|revised|accepted):? "
            rf"(?:\d{{1,2}} {MONTH}|{MONTH} \d{{1,2}},?) \d{{4}}",
            re.I,
        ),
    ),
    (
        "broken_markup",
        re.compile(
            r"\\begin\b|\\usepackage|\bmso-|</?[a-z][\w:-]*>",
            re.I,
        ),
    ),
    ("broken_words", re.compile(r"(?:\b[^\W\d_] ){7}|[A-Za-z]{36,}")),
    (
        "second_language",
        re.compile(
            r"\b(?:resumen|résumé|zusammenfassung|resumo|abstrak|riassunto)\b", re.I
        ),
    ),
)


@dataclass(frozen=True)
class Language:
    """Hold the rules that depend on the language of an abstract."""

    mismatch: str
    stopwords: frozenset[str]
    notice: re.Pattern[str]
    defects: tuple[tuple[str, re.Pattern[str]], ...]
    heading: re.Pattern[str]
    keywords: re.Pattern[str]
    glued: re.Pattern[str]
    sentence: re.Pattern[str]
    review: Callable[[str], str | None] | None = None


ENGLISH = Language(
    "not_english", STOPWORDS, NOTICE, DEFECTS, HEADING, KEYWORDS, GLUED, SENTENCE
)


def _doi(value: str | None) -> str:
    """Return one comparable DOI, or an empty string for any other URL."""
    match = re.fullmatch(
        r"(?:https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/\S+)",
        unquote(value or "").strip(),
    )
    return match[1].lower() if match else ""


def _pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
    if len(items) != len({key for key, _ in items}):
        raise ValueError("Repeated token")
    return dict(items)


def decode(index: str) -> str | None:
    """Rebuild text only when every position occurs exactly once without gaps."""
    try:
        tokens = json.loads(index, object_pairs_hook=_pairs)
    except (TypeError, ValueError):
        return None
    if not isinstance(tokens, dict) or not tokens:
        return None
    words: dict[int, str] = {}
    for token, positions in tokens.items():
        if not isinstance(positions, list):
            return None
        for position in positions:
            if type(position) is not int or position in words:
                return None
            words[position] = token
    if min(words, default=1) != 0 or max(words) != len(words) - 1:
        return None
    return " ".join(words[i] for i in range(len(words)))


def _space(token: str, glued: re.Pattern[str]) -> str:
    return token if re.search(r"[/@\\]|www", token) else glued.sub(" ", token)


def clean(raw: str, language: Language = ENGLISH) -> tuple[str, set[str]]:
    """Normalize presentation and report which conservative repairs applied."""
    repairs = set()

    def step(name: str, before: str, after: str) -> str:
        if after != before:
            repairs.add(name)
        return after

    text = unicodedata.normalize("NFC", raw)
    text = step("markup", text, TAG.sub("", html.unescape(text)))
    text = " ".join(step("invisible", text, INVISIBLE.sub("", text)).split())
    text = step("heading", text, language.heading.sub("", text))
    text = step("graphical_label", text, GRAPHICAL.sub("", text))
    # A keyword list near the end is metadata. Anywhere else it stays for rejection.
    tail = list(language.keywords.finditer(text))
    if len(tail) == 1 and len(text) - tail[0].start() <= 400:
        text = step("keywords", text, text[: tail[0].start()].rstrip())
    spaced = " ".join(_space(token, language.glued) for token in text.split())
    text = step("sentence_spacing", text, spaced)
    return text, repairs


def _fluent(words: list[str], stopwords: frozenset[str]) -> bool:
    """Require function words of the language overall and in every quarter of the text."""
    size = max(1, len(words) // 4)
    parts = [words[i * size : (i + 1) * size] for i in range(4)]
    share = [
        sum(word in stopwords for word in part) / max(1, len(part)) for part in parts
    ]
    return sum(share) / 4 >= 0.2 and min(share) >= 0.08


def defect(title: str, text: str, language: Language = ENGLISH) -> str | None:
    """Return the first quality problem, or None for a usable abstract."""
    if language.notice.search(title) or snapshot.NOTICE.match(title):
        return "title_notice"
    if language.defects[0][1].search(title):
        return "corrupt_characters"
    for name, pattern in language.defects:
        if pattern.search(text):
            return name
    if len(COMMAND.findall(text)) > 8:
        return "broken_markup"
    if language.keywords.search(text):
        return "embedded_keywords"
    words = WORD.findall(text.lower())
    if len(words) < MIN_WORDS or len(text) < MIN_CHARS:
        return "too_short"
    if len(text) > MAX_CHARS:
        return "too_long"
    if not ENDING.search(text):
        return "incomplete_ending"
    sentences = [part for part in language.sentence.split(text) if len(part) > 20]
    if len(sentences) < MIN_SENTENCES:
        return "too_few_sentences"
    if len(sentences) != len(set(sentences)):
        return "repeated_sentence"
    if not _fluent(words, language.stopwords):
        return language.mismatch
    if language.review and (reason := language.review(text)):
        return reason
    stems = {word[:5] for word in words if len(word) > 3}
    if not stems & {word[:5] for word in WORD.findall(title.lower()) if len(word) > 3}:
        return "title_mismatch"
    return None


def assess(
    row: dict[str, Any], work: dict[str, Any], language: Language = ENGLISH
) -> tuple[str | None, str, set[str]]:
    """Check provenance first, then rebuild and review the abstract."""
    doi = _doi(row["doi"])
    if not doi or {
        _doi(row["location_doi"]),
        _doi(row["landing_url"]),
        work["doi"],
    } != {doi}:
        return "doi_mismatch", "", set()
    if set(row["published_licenses"] or []) != {LICENSE}:
        return "conflicting_license", "", set()
    if not work["authors"] or len(work["authors"]) != row["authors_count"]:
        return "incomplete_authors", "", set()
    raw = decode(row["abstract"])
    if raw is None:
        return "invalid_positions", "", set()
    text, repairs = clean(raw, language)
    return defect(work["title"], text, language), text, repairs


def assess_pair(
    pair: tuple[dict[str, Any], dict[str, Any]],
) -> tuple[str | None, str, set[str]]:
    """Unpack one argument for process pools."""
    return assess(*pair)


def _key(text: str) -> str:
    return "".join(WORD.findall(unicodedata.normalize("NFKC", text).casefold()))


def fingerprint(text: str) -> bytes:
    """Compare normalized text without retaining it in memory."""
    return hashlib.blake2b(_key(text).encode(), digest_size=16).digest()


def mark_duplicates(
    documents: Iterable[dict[str, Any]], copies: Counter[bytes]
) -> Iterator[tuple[dict[str, Any], str | None]]:
    """Pair each document in ID order with the reason to drop it, if any."""
    kept = 0
    titles: set[bytes] = set()
    seen: dict[bytes, int] = {}
    for item in documents:
        if copies[fingerprint(item["text"])] > 1:
            # Identical text under several IDs cannot be attributed reliably.
            yield item, "shared_abstract"
            continue
        title = fingerprint(item["title"]) + str(item["year"]).encode()
        sentences = {
            fingerprint(part)
            for part in SENTENCE.split(item["text"])
            if len(part) >= 60
        }
        overlap = Counter(seen[part] for part in sentences if part in seen)
        if title in titles:
            yield item, "same_title_year"
        elif sentences and overlap and max(overlap.values()) * 2 >= len(sentences):
            yield item, "near_duplicate"
        else:
            titles.add(title)
            for part in sentences:
                seen.setdefault(part, kept)
            kept += 1
            yield item, None


def deduplicate(
    documents: Iterable[dict[str, Any]],
) -> tuple[list[dict[str, Any]], Counter[str]]:
    """Drop ambiguous shared abstracts and keep one record per publication."""
    documents = sorted(documents, key=lambda item: int(item["id"][1:]))
    copies = Counter(fingerprint(item["text"]) for item in documents)
    kept: list[dict[str, Any]] = []
    dropped: Counter[str] = Counter()
    for item, reason in mark_duplicates(documents, copies):
        if reason:
            dropped[reason] += 1
        else:
            kept.append(item)
    return kept, dropped


def read_catalog(path: Path, wanted: Collection[str]) -> Iterator[dict[str, Any]]:
    """Yield wanted rows, then fail unless every byte matches the manifest.

    Callers must exhaust the iterator before publishing anything derived from it.
    """
    manifest = json.loads(path.with_suffix(".manifest.json").read_text("utf-8"))
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for line in source:
            digest.update(line)
            match = CATALOG_ID.match(line)
            if match and match[1].decode() in wanted:
                yield json.loads(line)
    if digest.hexdigest() != manifest["sha256"]:
        raise ValueError(f"{path.name} does not match its manifest")


def select(
    files: list[Path], gates: tuple[tuple[str, str], ...] = GATES
) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    """Collect gated rows by work ID and count what remains after every gate."""
    import duckdb

    names = [str(path) for path in files]
    where = [
        " AND ".join(gate for _, gate in gates[: i + 1]) for i in range(len(gates))
    ]
    with duckdb.connect(config={"threads": min(4, os.cpu_count() or 1)}) as db:
        counts = ", ".join(f"count(*) FILTER ({gate})" for gate in where)
        totals = db.execute(
            f"SELECT count(*), {counts} FROM read_parquet(?)", [names]
        ).fetchone()
        assert totals is not None
        funnel = dict(zip(["input", *(name for name, _ in gates)], totals, strict=True))
        rows = db.execute(f"{COLUMNS} FROM read_parquet(?) WHERE {where[-1]}", [names])
        columns = [column[0] for column in rows.description]
        found: dict[str, dict[str, Any]] = {}
        while batch := rows.fetchmany(1024):
            for values in batch:
                row = dict(zip(columns, values, strict=True))
                key = api.work_id(row["id"])
                if key in found:
                    raise ValueError(f"Repeated work {key} across snapshot files")
                found[key] = row
    return found, funnel


def _quantiles(values: list[int]) -> dict[str, int]:
    values = sorted(values)
    marks = {"min": 0, "p10": 10, "median": 50, "p90": 90, "max": 100}
    return {
        name: values[(len(values) - 1) * mark // 100] for name, mark in marks.items()
    }


def make_document(work: dict[str, Any], text: str) -> dict[str, Any]:
    """Apply the record contract shared with the retrieval index."""
    return {
        **{name: work[name] for name in ("id", "title", "url", "year", "authors")},
        "field": work["field"],
        "license": LICENSE,
        "text": text,
    }


def encode(document: dict[str, Any]) -> bytes:
    """Serialize one record as a compact UTF-8 line."""
    line = json.dumps(document, ensure_ascii=False, separators=(",", ":"))
    return (line + "\n").encode()


def describe(
    entries: Iterable[tuple[dict[str, Any], str, Iterable[str]]],
) -> dict[str, Any]:
    """Aggregate retained records with their work type and applied repairs."""
    fields: defaultdict[str, Counter[str]] = defaultdict(Counter)
    periods: Counter[str] = Counter()
    licenses: Counter[str] = Counter()
    types: Counter[str] = Counter()
    repaired: Counter[str] = Counter()
    years, characters, words = [], [], []
    for item, kind, repairs in entries:
        first, last = next(p for p in PERIODS if p[0] <= item["year"] <= p[1])
        fields[item["field"]][f"{first}-{last}"] += 1
        periods[f"{first}-{last}"] += 1
        licenses[item["license"]] += 1
        types[kind] += 1
        repaired.update(repairs)
        years.append(item["year"])
        characters.append(len(item["text"]))
        words.append(len(item["text"].split()))
    if not years:
        raise ValueError("No abstract passed the quality checks")
    return {
        "documents": len(years),
        "repairs": repaired,
        "licenses": licenses,
        "types": types,
        "years": {"min": min(years), "max": max(years)},
        "periods": periods,
        "fields": {
            name: {"total": count.total(), **count} for name, count in fields.items()
        },
        "characters": _quantiles(characters),
        "words": _quantiles(words),
    }


def build(data: Path, cache: Path, report: Path) -> dict[str, Any]:
    """Write the ignored corpus and a report containing aggregates only."""
    if find_spec("duckdb") is None:
        raise ValueError(
            'Install the snapshot extra with pip install -e ".[snapshot]".'
        )
    import duckdb

    with ThreadPoolExecutor() as pool:
        files = list(
            pool.map(
                lambda shard: snapshot.prepare(cache, shard, False), snapshot.SHARDS
            )
        )
    rows, funnel = select(files)
    catalog = data / "extended.jsonl"
    manifest = json.loads(catalog.with_suffix(".manifest.json").read_text("utf-8"))
    works = {work["id"]: work for work in read_catalog(catalog, rows)}
    pairs = [
        (rows[key], works[key]) for key in sorted(works, key=lambda key: int(key[1:]))
    ]
    funnel["in_extended_catalog"] = len(pairs)
    rejected: Counter[str] = Counter()
    documents, details = [], {}
    with ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        results = pool.map(assess_pair, pairs, chunksize=256)
        for (row, work), (reason, text, repairs) in zip(pairs, results, strict=True):
            if reason:
                rejected[reason] += 1
                continue
            details[work["id"]] = (row["type"], repairs)
            documents.append(make_document(work, text))
    kept, duplicates = deduplicate(documents)
    summary = describe((item, *details[item["id"]]) for item in kept)
    payload = b"".join(map(encode, kept))
    summary |= {
        "schema_version": 1,
        "file": "abstracts.jsonl",
        "sha256": hashlib.sha256(payload).hexdigest(),
        "bytes": len(payload),
        "duckdb": duckdb.__version__,
        "inputs": {
            "catalog_sha256": manifest["sha256"],
            "revision": snapshot.REVISION,
            "shards": {shard.name: shard.sha256 for shard in snapshot.SHARDS},
        },
        "funnel": funnel,
        "rejected": rejected,
        "duplicates_removed": duplicates,
    }
    target = data / "rag"
    target.mkdir(exist_ok=True)
    report.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(summary, indent=2, sort_keys=True) + "\n").encode()
    for path, content in ((target / "abstracts.jsonl", payload), (report, encoded)):
        with TemporaryDirectory(dir=target) as tmp:
            temp = Path(tmp) / path.name
            temp.write_bytes(content)
            temp.replace(path)
    return summary


def main() -> None:
    """Build from verified local inputs without contacting any service."""
    parser = argparse.ArgumentParser(description=__doc__, epilog=NOTE)
    parser.add_argument("--cache-dir", type=Path, default=snapshot.CACHE)
    parser.add_argument("--report", type=Path, default=REPORT)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        summary = build(api.DATA, args.cache_dir, args.report)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")
    logging.info("RAG corpus: %d abstracts", summary["documents"])


if __name__ == "__main__":
    main()
