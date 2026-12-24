"""Build an optional German abstract corpus from the files pinned for the atlas."""

import argparse
import hashlib
import json
import logging
import re
import sys
from collections import Counter
from collections.abc import Iterable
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

NAME = "atlas-de.jsonl"
REPORT = Path(__file__).resolve().parents[2] / "docs/quality/rag-atlas-de.json"
GATES = (*rag.GATES[:-1], ("german_label", "language = 'de'"))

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
    defects=tuple(
        (name, SECOND_LANGUAGE)
        if name == "second_language"
        else (
            name,
            re.compile(f"{pattern.pattern}|{EXTRA[name]}", pattern.flags)
            if name in EXTRA
            else pattern,
        )
        for name, pattern in rag.DEFECTS
    ),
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
    sentence=re.compile(
        r"(?:(?<=[^\W\d_]{3}[.!?])|(?<=[)\]%“”\"»][.!?])|(?<=\d{4}[.!?]))"
        + "".join(rf"(?<!\b{word}\.)" for word in ABBREVIATIONS)
        + r"\s+(?=[A-ZÄÖÜ„“\"»(\[])"
    ),
    review=review,
)


def _names(item: dict[str, Any]) -> tuple[int, tuple[bytes, ...]]:
    return item["year"], tuple(sorted(map(rag.fingerprint, item["authors"])))


def compare(
    english: Path, documents: Iterable[dict[str, Any]]
) -> tuple[set[str], set[str], dict[str, Any]]:
    """Find works that the English corpus already holds, and likely translations.

    Only the German keys stay in memory, so the English file can be large.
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
    with english.open("rb") as source:
        for line in source:
            if not line.endswith(b"\n"):
                raise ValueError(f"{english.name} ends with an incomplete line")
            digest.update(line)
            count += 1
            item = json.loads(line)
            for key in keys(item):
                known |= by_key.get(key, set())
            related |= by_names.get(_names(item), set())
    if not count:
        raise ValueError(f"{english.name} is empty")
    summary = {"file": english.name, "sha256": digest.hexdigest(), "documents": count}
    return known, related, summary


def _append(english: Path, digest: str, payload: bytes, output: Path) -> None:
    """Copy the compared bytes and add the German records after them."""
    copied = hashlib.sha256()
    with english.open("rb") as source, output.open("wb") as target:
        while chunk := source.read(1024 * 1024):
            copied.update(chunk)
            target.write(chunk)
        target.write(payload)
    if copied.hexdigest() != digest:
        raise ValueError(f"{english.name} changed during the build")


def _collect(
    files: list[tuple[snapshot.Shard, Path]],
) -> tuple[dict[str, dict[str, Any]], Counter[str], int]:
    rows: dict[str, dict[str, Any]] = {}
    funnel: Counter[str] = Counter()
    repeated = 0
    for shard, path in files:
        found, counts = rag.select([path], GATES)
        funnel.update(counts)
        repeated += len(found.keys() & rows.keys())
        rows = found | rows
        logging.info("%s: %d German candidates", shard.name, len(found))
    return rows, funnel, repeated


def build(
    data: Path,
    cache: Path,
    pins: Path,
    english: Path,
    report: Path,
    *,
    combined: Path | None = None,
    replace: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Select German abstracts offline. A dry run measures without writing."""
    target = data / "rag" / NAME
    outputs = [target, report, *([combined] if combined else [])]
    catalog = data / atlas.NAME
    inputs = (english, catalog, catalog.with_suffix(".manifest.json"), pins)
    if len({path.resolve() for path in (*outputs, *inputs)}) != len(outputs) + 4:
        raise ValueError("Inputs and outputs must be different files")
    if not dry_run:
        atlas._guard(tuple(outputs), replace)
    if not english.is_file():
        raise FileNotFoundError(
            f"Missing {english}. Build the English corpus first or use --against."
        )
    shards = atlas.load_pins(pins)
    snapshot.find_base(data)
    import duckdb

    manifest = json.loads(catalog.with_suffix(".manifest.json").read_text("utf-8"))
    if [part["sha256"] for part in manifest["snapshot"]["shards"]] != [
        shard.sha256 for shard in shards
    ]:
        raise ValueError("The atlas catalog was built from different pins")
    rows, funnel, repeated = _collect(atlas._prepare(cache, shards, False))
    rejected: Counter[str] = Counter()
    documents: list[dict[str, Any]] = []
    details: dict[str, tuple[str, set[str]]] = {}
    for work in rag.read_catalog(catalog, rows):
        row = rows[work["id"]]
        funnel["in_atlas_catalog"] += 1
        reason, text, repairs = rag.assess(row, work, GERMAN)
        if reason:
            rejected[reason] += 1
            continue
        details[work["id"]] = (row["type"], repairs)
        documents.append(rag.make_document(work, text))
    known, related, compared = compare(english, documents)
    documents.sort(key=lambda item: int(item["id"][1:]))
    # Copies are counted before any removal, so a shared text never survives.
    copies = Counter(rag.fingerprint(item["text"]) for item in documents)
    duplicates = Counter(repeated_id=repeated, in_english_corpus=len(known))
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
        "file": NAME,
        "language": "de",
        "sha256": hashlib.sha256(payload).hexdigest(),
        "bytes": len(payload),
        "duckdb": duckdb.__version__,
        "inputs": {
            "catalog_sha256": manifest["sha256"],
            "english_corpus": compared,
            "revision": snapshot.REVISION,
            "shards": {shard.name: shard.sha256 for shard in shards},
        },
        "funnel": funnel,
        "rejected": rejected,
        "duplicates_removed": +duplicates,
        "same_authors_and_year_in_english_corpus": sum(
            item["id"] in related for item in kept
        ),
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
                _append(english, compared["sha256"], payload, draft)
            drafts.append((draft, path))
        # Nothing is replaced before every file is complete.
        for draft, path in drafts:
            draft.replace(path)
    finally:
        for folder in folders:
            folder.cleanup()
    return summary


def main() -> None:
    """Measure or build from verified local files without contacting any service."""
    parser = argparse.ArgumentParser(description=__doc__, epilog=rag.NOTE)
    parser.add_argument("--data-dir", type=Path, default=api.DATA)
    parser.add_argument("--cache-dir", type=Path, default=snapshot.CACHE)
    parser.add_argument("--pins", type=Path, default=atlas.PINS)
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument(
        "--against",
        type=Path,
        help="English corpus to compare with (default: rag/atlas.jsonl)",
    )
    parser.add_argument(
        "--combined",
        type=Path,
        help="Also write the English corpus followed by the German records",
    )
    parser.add_argument("--replace", action="store_true", help="Replace earlier output")
    parser.add_argument(
        "--dry-run", action="store_true", help="Print the report and write no files"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    english = args.against or args.data_dir / "rag" / atlas.NAME
    try:
        summary = build(
            args.data_dir,
            args.cache_dir,
            args.pins,
            english,
            args.report,
            combined=args.combined,
            replace=args.replace,
            dry_run=args.dry_run,
        )
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")
    if args.dry_run:
        sys.stdout.write(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    logging.info("rag/%s: %d abstracts", NAME, summary["documents"])


if __name__ == "__main__":
    main()
