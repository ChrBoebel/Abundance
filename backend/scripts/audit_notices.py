"""Compare one local corpus with a pinned Retraction Watch export by exact DOI, offline."""

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, BinaryIO
from urllib.parse import unquote

SOURCE = (
    "https://gitlab.com/crossref/retraction-watch-data/-/raw/"
    "067a3c4832d22af35b7700c5eea60499e6df102d/retraction_watch.csv"
)
SHA256 = "24701a3c4db51a9d4c60b482af56f90f5bb24da1f2b123a5f66371f8ccdf19ed"
NOTE = (
    "A notice is a record from an external database, not an assessment of the study by this "
    "project. No match says nothing about the quality of a work."
)
RETRACTION, CONCERN = "Retraction", "Expression of concern"
CORRECTION, REINSTATEMENT = "Correction", "Reinstatement"
STATUS = {
    RETRACTION: "retracted",
    REINSTATEMENT: "reinstated",
    CONCERN: "expression_of_concern",
    CORRECTION: "corrected",
}
COLUMNS = (
    "Title",
    "RetractionDate",
    "RetractionDOI",
    "OriginalPaperDOI",
    "RetractionNature",
)
DOI = re.compile(r"10\.[0-9]{4,9}/\S+")
LINK = re.compile(r"https?://(?:dx\.|www\.)?doi\.org/", re.I)
SEVERAL = re.compile(r"[;,|](?:doi:|https?://\S*?/)?10\.[0-9]{4,9}/")
UPPER = {code: code + 32 for code in range(ord("A"), ord("Z") + 1)}


def normalize_doi(value: str) -> str | None:
    """Return one comparable DOI, or None if the value is not exactly one DOI.

    DOI names ignore ASCII case only. Percent signs are decoded in links alone,
    because they can be a real part of a bare DOI. Nothing else is repaired.
    """
    text = value.strip()
    if link := LINK.match(text):
        text = text[link.end() :]
        if "?" in text or "#" in text:
            return None
        text = unquote(text)
    elif text[:4].lower() == "doi:":
        text = text[4:].lstrip()
    if (
        not DOI.fullmatch(text)
        or SEVERAL.search(text)
        or "\ufffd" in text
        or any(unicodedata.category(char) in ("Cc", "Cf") for char in text)
    ):
        return None
    return text.translate(UPPER)


def work_doi(work: dict[str, Any]) -> tuple[str | None, str]:
    """Return the DOI of a corpus record and how reliable the record states it."""
    stated = work.get("doi") or ""
    url = work.get("url") or ""
    if not isinstance(stated, str) or not isinstance(url, str):
        return None, "invalid"
    link = normalize_doi(url) if LINK.match(url.strip()) else None
    if not stated.strip():
        if LINK.match(url.strip()):
            return link, "reliable" if link else "invalid"
        return None, "missing"
    doi = normalize_doi(stated)
    if doi is None:
        return None, "invalid"
    if link not in (None, doi):
        return None, "conflicting"
    return doi, "reliable"


@dataclass(frozen=True, order=True)
class Notice:
    """One notice. An empty date or DOI means that the export has no usable value."""

    date: str
    nature: str
    doi: str


@dataclass
class Notices:
    """Hold notices by the DOI of the original work, never by their own DOI."""

    by_original: dict[str, set[Notice]] = field(default_factory=dict)
    notice_dois: dict[str, set[str]] = field(default_factory=dict)
    shared: set[str] = field(default_factory=set)
    summary: dict[str, Any] = field(default_factory=dict)


def _date(value: str) -> str:
    """Convert the month-first dates of the export."""
    try:
        return datetime.strptime(value.strip(), "%m/%d/%Y %H:%M").date().isoformat()
    except ValueError:
        return ""


def _lines(source: BinaryIO, digest: Any) -> Iterator[str]:
    for line in source:
        digest.update(line)
        yield line.decode("utf-8")


def read_notices(path: Path, sha256: str = SHA256) -> Notices:
    """Load the needed columns and fail unless the file matches its pin."""
    result = Notices()
    digest = hashlib.sha256()
    count: Counter[str] = Counter()
    natures: Counter[str] = Counter()
    titles: defaultdict[str, set[bytes]] = defaultdict(set)
    with path.open("rb") as source:
        rows = csv.reader(_lines(source, digest), strict=True)
        header = next(rows, [])
        if any(header.count(name) != 1 for name in COLUMNS):
            raise ValueError("The notice export has unexpected columns")
        places = [header.index(name) for name in COLUMNS]
        for row in rows:
            if len(row) != len(header):
                raise ValueError(f"Notice export: damaged row {rows.line_num}")
            title, date, notice, original, nature = (row[i] for i in places)
            if nature not in STATUS:
                raise ValueError(f"Notice export: unknown type in row {rows.line_num}")
            count["records"] += 1
            natures[nature] += 1
            doi, own = normalize_doi(original), normalize_doi(notice)
            if doi is None:
                count["without_reliable_original_doi"] += 1
                continue
            count["notice_doi_equals_original_doi"] += own == doi
            event = Notice(_date(date), nature, own or "")
            result.by_original.setdefault(doi, set()).add(event)
            if own and own != doi:
                result.notice_dois.setdefault(own, set()).add(doi)
            # Titles only reveal that one DOI stands for several papers.
            key = " ".join(title.casefold().split()).encode()
            titles[doi].add(hashlib.blake2b(key, digest_size=8).digest())
    if digest.hexdigest() != sha256:
        raise ValueError("The notice export does not match the expected SHA-256")
    result.shared = {doi for doi, keys in titles.items() if len(keys) > 1}
    result.summary = {
        "url": SOURCE if sha256 == SHA256 else None,
        "sha256": sha256,
        **{name: count[name] for name in ("records", "without_reliable_original_doi")},
        "notice_doi_equals_original_doi": count["notice_doi_equals_original_doi"],
        "original_dois": len(result.by_original),
        "original_dois_shared_by_several_papers": len(result.shared),
        "types": natures,
    }
    return result


def classify(events: Iterable[Notice]) -> tuple[str | None, str | None, list[str]]:
    """Return the last status that follows safely, its date, and open doubts.

    Only a later reinstatement lifts a retraction. A correction lifts nothing.
    """
    events = sorted(set(events))
    if len({event.nature for event in events}) == 1:
        return STATUS[events[0].nature], events[-1].date or None, []
    doubts: set[str] = set()
    days: defaultdict[str, set[str]] = defaultdict(set)
    for event in events:
        if event.date:
            days[event.date].add(event.nature)
        else:
            doubts.add("undated_notice")
    status = since = None
    for day, natures in sorted(days.items()):
        if {RETRACTION, REINSTATEMENT} <= natures:
            doubts.add("retraction_and_reinstatement_on_one_day")
            continue
        for nature in (RETRACTION, REINSTATEMENT, CONCERN, CORRECTION):
            if nature in natures:
                break
        if nature in (CONCERN, CORRECTION) and status == STATUS[RETRACTION]:
            doubts.add("other_notice_after_retraction")
        elif nature == CORRECTION and status == STATUS[CONCERN]:
            doubts.add("correction_after_expression_of_concern")
        elif nature != CORRECTION or status != STATUS[REINSTATEMENT]:
            status, since = STATUS[nature], day
    return status, since, sorted(doubts)


def describe(doi: str, notices: Notices) -> dict[str, Any]:
    """Summarize all notices for one original work without choosing between papers."""
    events = sorted(notices.by_original[doi])
    status, since, doubts = classify(events)
    if doi in notices.shared:
        status, since = None, None
        doubts.append("doi_shared_by_several_papers")
    if notices.notice_dois.get(doi, set()) - {doi}:
        doubts.append("doi_also_used_for_another_notice")
    return {
        "doi": doi,
        "status": status,
        "status_date": since,
        "uncertain": sorted(doubts),
        "notices": [
            {"type": e.nature, "date": e.date or None, "doi": e.doi or None}
            for e in events
        ],
    }


def audit(
    corpus: Path, notices: Notices
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Read a corpus line by line and return anonymous counts plus the matches."""
    digest = hashlib.sha256()
    dois: Counter[str] = Counter(reliable=0, missing=0, invalid=0, conflicting=0)
    found: Counter[str] = Counter()
    records = only_notice = 0
    with corpus.open("rb") as source:
        for number, line in enumerate(source, 1):
            digest.update(line)
            try:
                work = json.loads(line)
            except ValueError:
                work = None
            if not isinstance(work, dict):
                # The parser message would quote the record.
                raise ValueError(f"Corpus line {number} is not a JSON object")
            records += 1
            doi, quality = work_doi(work)
            dois[quality] += 1
            if doi in notices.by_original:
                found[doi] += 1
            elif doi in notices.notice_dois:
                only_notice += 1
    if not records:
        raise ValueError("The corpus is empty")
    matches = [describe(doi, notices) for doi in sorted(found)]
    status: Counter[str] = Counter()
    types: Counter[str] = Counter()
    doubts: Counter[str] = Counter()
    doubtful = 0
    for match in matches:
        works = found[match["doi"]]
        status[match["status"] or "undetermined"] += works
        types.update(
            dict.fromkeys({notice["type"] for notice in match["notices"]}, works)
        )
        doubts.update(dict.fromkeys(match["uncertain"], works))
        doubtful += works * bool(match["uncertain"])
    report = {
        "schema_version": 1,
        "note": NOTE,
        "source": notices.summary,
        "corpus": {
            "file": corpus.name,
            "sha256": digest.hexdigest(),
            "records": records,
            "doi": dois,
        },
        "matched": {
            "records": found.total(),
            "distinct_dois": len(found),
            "status": status,
            "with_notice_type": types,
            "uncertain_records": doubtful,
            "uncertain": doubts,
        },
        "unmatched": {
            "without_reliable_doi": records - dois["reliable"],
            "with_reliable_doi": dois["reliable"] - found.total(),
            "doi_known_only_as_notice": only_notice,
        },
    }
    return report, matches


def write_matches(
    path: Path, report: dict[str, Any], matches: list[dict[str, Any]], replace: bool
) -> None:
    """Write the private list with owner-only access and an atomic rename."""
    if path.exists() and not replace:
        raise FileExistsError("Use --replace to overwrite the existing match list")
    content = {
        "note": NOTE,
        "source_sha256": report["source"]["sha256"],
        "corpus_sha256": report["corpus"]["sha256"],
        "matches": matches,
    }
    with TemporaryDirectory(dir=path.parent, suffix=".tmp") as folder:
        draft = Path(folder) / path.name
        draft.touch(mode=0o600)
        draft.write_text(
            json.dumps(content, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            "utf-8",
        )
        draft.replace(path)


def main() -> None:
    """Print aggregate counts and write DOIs only on request."""
    parser = argparse.ArgumentParser(description=__doc__, epilog=NOTE)
    parser.add_argument("notices", type=Path, help="Local Retraction Watch CSV")
    parser.add_argument("corpus", type=Path, help="Local JSONL corpus")
    parser.add_argument(
        "--sha256", default=SHA256, help="Expected hash of another CSV release"
    )
    parser.add_argument(
        "--matches", type=Path, help="Private JSON list of matched DOIs, not for Git"
    )
    parser.add_argument("--replace", action="store_true", help="Replace --matches")
    args = parser.parse_args()
    try:
        if args.matches:
            inputs = {args.notices.resolve(), args.corpus.resolve()}
            if args.matches.resolve() in inputs:
                raise ValueError("The match list must not replace an input")
            if args.matches.exists() and not args.replace:
                raise FileExistsError(
                    "Use --replace to overwrite the existing match list"
                )
        report, matches = audit(args.corpus, read_notices(args.notices, args.sha256))
        if args.matches:
            write_matches(args.matches, report, matches, args.replace)
    except (OSError, ValueError, csv.Error) as exc:
        # Operating system errors would otherwise repeat a private path.
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else exc
        parser.exit(1, f"{reason}\n")
    json.dump(report, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
