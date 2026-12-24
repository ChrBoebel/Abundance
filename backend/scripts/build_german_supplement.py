"""Build an optional German abstract corpus from the files pinned for the atlas."""

import argparse
import hashlib
import json
import logging
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING or __package__:
    from scripts import build_atlas as atlas
    from scripts import build_rag_corpus as rag
    from scripts import extend_snapshot as snapshot
    from scripts import ingest_openalex as api
else:
    import build_atlas as atlas
    import build_rag_corpus as rag
    import extend_snapshot as snapshot
    import ingest_openalex as api

QUALITY = Path(__file__).resolve().parents[2] / "docs/quality"

# Words such as "in", "an" and "was" exist in both languages and prove nothing.
SHARED = frozenset({"in", "an", "was"})
ENGLISH_WORDS = rag.STOPWORDS - SHARED
STOPWORDS = frozenset(
    "der die das den dem des ein eine einer eines einem einen und oder aber sowie von vom"
    " zu zum zur mit für auf aus bei beim durch über um nach vor im am ist sind war waren"
    " wird werden wurde wurden hat haben kann können sich nicht auch als wie dass es sie"
    " wir dieser diese dieses diesem diesen zwischen unter gegen ohne bis noch nur sein ihre".split()
)
MONTH = (
    r"(?:jan|feb|mär|maerz|apr|mai|jun|jul|aug|sep|okt|nov|dez)[a-zäöü]*\.?|\d{1,2}\."
)
EXTRA = {
    # Undecoded umlauts, detached dots and question marks inside a word.
    "corrupt_characters": r"Ã|¨|[a-zäöüß]\?[a-zäöüß]",
    "retraction_notice": r"\bdiese[rs]? (?:artikel|beitrag|aufsatz|arbeit) (?:wurde|ist|wird) zurückgezogen",
    "rights_notice": r"alle rechte vorbehalten|\blizenziert unter\b|urheberrechtlich geschützt\W*$",
    "truncated": r"\b(?:weiterlesen|mehr lesen|gekürzt)\]?\W*$",
    "page_furniture": (
        r"zitiervorschlag|bitte zitieren|\bzitierweise:|\bkeine? (?:abstract|zusammenfassung)\b"
        r"|\b(?:eingegangen|eingereicht|angenommen|akzeptiert|publiziert|veröffentlicht)"
        rf"(?: am)?:? \d{{1,2}}\. ?(?:{MONTH}) ?\d{{4}}"
    ),
}
# "Zusammenfassung" is an ordinary German noun, unlike the headings listed here.
SECOND_LANGUAGE = re.compile(
    r"\b(?:abstract|summary|resumen|résumé|resumo|abstrak|riassunto)\b", re.I
)
ABBREVIATIONS = "bzw vgl ggf evtl inkl sog etc Abb Tab Bsp Prof Mio Mrd".split()
# "Vor- und Nachteile" is correct German. "Unter- suchung" is a leftover line break.
HYPHENATED = re.compile(
    r"[^\W\d_]{2}- (?!(?:und|oder|bzw|sowie|als|wie|noch|bis|aber|statt)\b)[a-zäöüß]{2}"
)


def review(text: str) -> str | None:
    """Find foreign sentences and lost characters inside a mostly German text."""
    for part in rag.SENTENCE.split(text):
        words = rag.WORD.findall(part.lower())
        english = sum(word in ENGLISH_WORDS for word in words)
        if (
            len(words) >= 6
            and english * 5 >= len(words)
            and english > sum(word in STOPWORDS for word in words)
        ):
            return "mixed_language"
    # Eighty German words without a single umlaut point to a lossy conversion.
    if not re.search("[äöüß]", text, re.I):
        return "missing_umlauts"
    return "broken_words" if len(HYPHENATED.findall(text)) > 2 else None


def extend_defects(
    extra: Mapping[str, str], second_language: re.Pattern[str]
) -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Add local wording to the English defects and keep their order and flags."""
    return tuple(
        (name, second_language)
        if name == "second_language"
        else (
            name,
            re.compile(f"{pattern.pattern}|{extra[name]}", pattern.flags)
            if name in extra
            else pattern,
        )
        for name, pattern in rag.DEFECTS
    )


def sentence_end(capitals: str, abbreviations: Iterable[str]) -> re.Pattern[str]:
    """Split before a capital, but not after ordinals and short abbreviations."""
    return re.compile(
        r"(?:(?<=[^\W\d_]{3}[.!?])|(?<=[)\]%“”\"»][.!?])|(?<=\d{4}[.!?]))"
        + "".join(rf"(?<!\b{word}\.)" for word in abbreviations)
        + rf"\s+(?=[{capitals}])"
    )


GERMAN = rag.Language(
    mismatch="not_german",
    stopwords=STOPWORDS,
    notice=re.compile(
        rag.NOTICE.pattern
        + r"|^\W*(?:berichtigung|korrigend|korrektur zu|zurückgezogen|rückzug|nachruf|vorwort"
        r"|leserbrief|rezension|buchbesprechung|erwiderung|replik"
        r"|(?:kommentar|stellungnahme|antwort) (?:zu|auf)\b)",
        re.I,
    ),
    defects=extend_defects(EXTRA, SECOND_LANGUAGE),
    heading=re.compile(
        r"^(?:(?i:zusammenfassung|kurzfassung|kurzzusammenfassung|abstract|abstrakt|summary)"
        r"(?:\s*[.:\-–—]+\s*|\s+(?=[A-ZÄÖÜ0-9„]))(?=\S)){1,2}"
    ),
    keywords=re.compile(
        r"\s*\b(?:key ?words?(?: and phrases)?|index terms|schl(?:ü|ue)sselw(?:ö|oe)rter|schlüsselbegriffe"
        r"|schlagw(?:ö|oe)rter|schlagworte|stichw(?:ö|oe)rter|stichworte)\s*[:：—–-]",
        re.I,
    ),
    glued=re.compile(
        r"(?<=[a-zäöüß]{3}[.!?])"
        r"(?=[A-ZÄÖÜ][a-zäöüß]{2}|(?:Es|Er|In|Im|Am|An|Da|So|Zu|Um|Ob)$)"
    ),
    # Ordinals and abbreviations such as "19. Jahrhundert" and "z. B." end no sentence.
    sentence=sentence_end(r"A-ZÄÖÜ„“\"»(\[", ABBREVIATIONS),
    review=review,
)


@dataclass(frozen=True)
class Supplement:
    """Describe one optional addition to an existing corpus file."""

    file: str
    # Language code, gate name and rules. The code is also the required label.
    languages: tuple[tuple[str, str, rag.Language], ...]
    base_file: str
    base: str
    records: str

    @property
    def report(self) -> Path:
        """Return the default place of the aggregate report."""
        return QUALITY / f"rag-{Path(self.file).stem}.json"


SUPPLEMENT = Supplement(
    "atlas-de.jsonl",
    (("de", "german_label", GERMAN),),
    atlas.NAME,
    "English",
    "German",
)


def _names(item: dict[str, Any]) -> tuple[int, tuple[bytes, ...]]:
    return item["year"], tuple(sorted(map(rag.fingerprint, item["authors"])))


def compare(
    base: Path, documents: Iterable[dict[str, Any]]
) -> tuple[set[str], set[str], dict[str, Any]]:
    """Find works that the base corpus already holds, and likely translations.

    Only the keys of the new documents stay in memory, so the base can be large.
    """
    by_key: dict[Any, set[str]] = {}
    by_names: dict[Any, set[str]] = {}

    def keys(item: dict[str, Any]) -> tuple[Any, ...]:
        return (
            item["id"],
            item["url"].casefold(),
            (item["year"], rag.fingerprint(item["title"])),
            rag.fingerprint(item["text"]),
        )

    for item in documents:
        for key in keys(item):
            by_key.setdefault(key, set()).add(item["id"])
        if len(item["authors"]) > 1:
            by_names.setdefault(_names(item), set()).add(item["id"])
    known: set[str] = set()
    related: set[str] = set()
    digest, count = hashlib.sha256(), 0
    with base.open("rb") as source:
        for line in source:
            if not line.endswith(b"\n"):
                raise ValueError(f"{base.name} ends with an incomplete line")
            digest.update(line)
            count += 1
            item = json.loads(line)
            for key in keys(item):
                known |= by_key.get(key, set())
            related |= by_names.get(_names(item), set())
    if not count:
        raise ValueError(f"{base.name} is empty")
    summary = {"file": base.name, "sha256": digest.hexdigest(), "documents": count}
    return known, related, summary


def _append(base: Path, digest: str, payload: bytes, output: Path) -> None:
    """Copy the compared bytes and add the new records after them."""
    copied = hashlib.sha256()
    with base.open("rb") as source, output.open("wb") as target:
        while chunk := source.read(1024 * 1024):
            copied.update(chunk)
            target.write(chunk)
        target.write(payload)
    if copied.hexdigest() != digest:
        raise ValueError(f"{base.name} changed during the build")


def _collect(
    files: list[tuple[snapshot.Shard, Path]], supplement: Supplement
) -> tuple[dict[str, dict[str, Any]], Counter[str], int]:
    rows: dict[str, dict[str, Any]] = {}
    funnel: Counter[str] = Counter()
    repeated = 0
    for shard, path in files:
        for code, gate, _ in supplement.languages:
            gates = (*rag.GATES[:-1], (gate, f"language = '{code}'"))
            found, counts = rag.select([path], gates)
            # Every language passes the same first gates, which count once.
            first = code == supplement.languages[0][0]
            funnel.update(counts if first else {gate: counts[gate]})
            repeated += len(found.keys() & rows.keys())
            for key, row in found.items():
                rows.setdefault(key, row | {"language": code})
            logging.info("%s: %d %s candidates", shard.name, len(found), code)
    return rows, funnel, repeated


def build(
    data: Path,
    cache: Path,
    pins: Path,
    base: Path,
    report: Path,
    *,
    supplement: Supplement = SUPPLEMENT,
    combined: Path | None = None,
    replace: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Select abstracts for a supplement offline. A dry run measures without writing."""
    target = data / "rag" / supplement.file
    outputs = [target, report, *([combined] if combined else [])]
    catalog = data / atlas.NAME
    inputs = (base, catalog, catalog.with_suffix(".manifest.json"), pins)
    if len({path.resolve() for path in (*outputs, *inputs)}) != len(outputs) + 4:
        raise ValueError("Inputs and outputs must be different files")
    if not dry_run:
        atlas._guard(tuple(outputs), replace)
    if not base.is_file():
        raise FileNotFoundError(
            f"Missing {base}. Build the {supplement.base} corpus first or use --against."
        )
    shards = atlas.load_pins(pins)
    snapshot.find_base(data)
    import duckdb

    manifest = json.loads(catalog.with_suffix(".manifest.json").read_text("utf-8"))
    if [part["sha256"] for part in manifest["snapshot"]["shards"]] != [
        shard.sha256 for shard in shards
    ]:
        raise ValueError("The atlas catalog was built from different pins")
    rows, funnel, repeated = _collect(atlas._prepare(cache, shards, False), supplement)
    rules = {code: language for code, _, language in supplement.languages}
    candidates = Counter(row["language"] for row in rows.values())
    refused: dict[str, Counter[str]] = {code: Counter() for code in rules}
    documents: list[dict[str, Any]] = []
    details: dict[str, tuple[str, set[str]]] = {}
    languages: dict[str, str] = {}
    for work in rag.read_catalog(catalog, rows):
        row = rows[work["id"]]
        funnel["in_atlas_catalog"] += 1
        code = languages[work["id"]] = row["language"]
        reason, text, repairs = rag.assess(row, work, rules[code])
        if reason:
            refused[code][reason] += 1
            continue
        details[work["id"]] = (row["type"], repairs)
        documents.append(rag.make_document(work, text))
    known, related, compared = compare(base, documents)
    documents.sort(key=lambda item: int(item["id"][1:]))
    # Copies are counted before any removal, so a shared text never survives.
    copies = Counter(rag.fingerprint(item["text"]) for item in documents)
    rejected = sum(refused.values(), Counter[str]())
    corpus = f"{supplement.base.lower()}_corpus"
    duplicates = Counter({"repeated_id": repeated, f"in_{corpus}": len(known)})
    kept = []
    remaining = (item for item in documents if item["id"] not in known)
    for item, reason in rag.mark_duplicates(remaining, copies):
        if reason:
            duplicates[reason] += 1
        else:
            kept.append(item)
    if not kept:
        logging.warning("Rejected: %s", json.dumps(rejected, sort_keys=True))
    payload = b"".join(map(rag.encode, kept))
    summary = rag.describe((item, *details[item["id"]]) for item in kept)
    summary |= {
        "schema_version": 1,
        "file": supplement.file,
        "language": " ".join(rules),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "bytes": len(payload),
        "duckdb": duckdb.__version__,
        "inputs": {
            "catalog_sha256": manifest["sha256"],
            corpus: compared,
            "revision": snapshot.REVISION,
            "shards": {shard.name: shard.sha256 for shard in shards},
        },
        "funnel": funnel,
        "rejected": rejected,
        "duplicates_removed": +duplicates,
        f"same_authors_and_year_in_{corpus}": sum(
            item["id"] in related for item in kept
        ),
    }
    if len(rules) > 1:
        retained = Counter(languages[item["id"]] for item in kept)
        summary["languages"] = {
            code: {
                "candidates": candidates[code],
                "rejected": refused[code],
                "documents": retained[code],
            }
            for code in rules
        }
    if dry_run:
        return summary
    contents = {
        target: payload,
        report: (json.dumps(summary, indent=2, sort_keys=True) + "\n").encode(),
    }
    drafts: list[tuple[Path, Path]] = []
    folders: list[TemporaryDirectory[str]] = []
    try:
        for path in outputs:
            path.parent.mkdir(parents=True, exist_ok=True)
            folders.append(TemporaryDirectory(dir=path.parent, suffix=".tmp"))
            draft = Path(folders[-1].name) / path.name
            if path in contents:
                draft.write_bytes(contents[path])
            else:
                _append(base, compared["sha256"], payload, draft)
            drafts.append((draft, path))
        # Nothing is replaced before every file is complete.
        for draft, path in drafts:
            draft.replace(path)
    finally:
        for folder in folders:
            folder.cleanup()
    return summary


def main(
    supplement: Supplement = SUPPLEMENT, description: str | None = __doc__
) -> None:
    """Measure or build from verified local files without contacting any service."""
    parser = argparse.ArgumentParser(description=description, epilog=rag.NOTE)
    parser.add_argument("--data-dir", type=Path, default=api.DATA)
    parser.add_argument("--cache-dir", type=Path, default=snapshot.CACHE)
    parser.add_argument("--pins", type=Path, default=atlas.PINS)
    parser.add_argument("--report", type=Path, default=supplement.report)
    parser.add_argument(
        "--against",
        type=Path,
        help=f"{supplement.base} corpus to compare with (default: rag/{supplement.base_file})",
    )
    parser.add_argument(
        "--combined",
        type=Path,
        help=f"Also write the {supplement.base} corpus followed by the {supplement.records} records",
    )
    parser.add_argument("--replace", action="store_true", help="Replace earlier output")
    parser.add_argument(
        "--dry-run", action="store_true", help="Print the report and write no files"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    base = args.against or args.data_dir / "rag" / supplement.base_file
    try:
        summary = build(
            args.data_dir,
            args.cache_dir,
            args.pins,
            base,
            args.report,
            supplement=supplement,
            combined=args.combined,
            replace=args.replace,
            dry_run=args.dry_run,
        )
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")
    if args.dry_run:
        sys.stdout.write(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    logging.info("rag/%s: %d abstracts", supplement.file, summary["documents"])


if __name__ == "__main__":
    main()
