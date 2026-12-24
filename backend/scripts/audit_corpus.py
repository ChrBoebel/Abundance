"""Verify an OpenAlex export against its manifest and report search coverage offline."""

import argparse
import hashlib
import json
import lzma
import re
import sys
from array import array
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import quote

SAMPLE = Path(__file__).resolve().parents[1] / "data/sample.jsonl"
WINDOWS = ("1800-2019", "2020-2023", "2024-2026")
# These exports append snapshot files to the original API records.
SUPPLEMENTED = ("extended.jsonl", "atlas.jsonl")
WORK_ID = re.compile(r"W[0-9]+")
KEYS = set(
    "id title authors year venue doi url citations field references openAccess source keywords".split()
)


@dataclass(slots=True)
class _Works:
    """Store the values needed across both passes in arrays, one slot per work."""

    positions: dict[str, int] = field(default_factory=dict)
    years: "array[int]" = field(default_factory=lambda: array("H"))
    # An unknown citation count is stored as -1.
    citations: "array[int]" = field(default_factory=lambda: array("q"))
    incoming: "array[int]" = field(default_factory=lambda: array("I"))
    has_local_reference: bytearray = field(default_factory=bytearray)

    def add(self, key: str, year: int, citations: int | None) -> None:
        self.positions[key] = len(self.years)
        self.years.append(year)
        self.citations.append(-1 if citations is None else citations)
        self.incoming.append(0)
        self.has_local_reference.append(False)


class _TitleGroups:
    """Count works sharing a title and year without keeping titles in memory."""

    def __init__(self) -> None:
        self.buckets = [bytearray() for _ in range(256)]

    def add(self, title: str, year: int) -> None:
        # JSON escapes may contain lone surrogates that UTF-8 rejects by default.
        value = f"{year} {title.casefold()}".encode("utf-8", "surrogatepass")
        digest = hashlib.blake2b(value, digest_size=16).digest()
        self.buckets[digest[0]] += digest

    def shared(self) -> int:
        total = 0
        for bucket in self.buckets:
            groups = Counter(
                bytes(bucket[i : i + 16]) for i in range(0, len(bucket), 16)
            )
            total += sum(n for n in groups.values() if n > 1)
        return total


def _median(counts: Counter[int]) -> int | float | None:
    """Return the median from value counts, matching statistics.median."""
    total = counts.total()
    if not total:
        return None
    lower: int | None = None
    passed = 0
    for value in sorted(counts):
        passed += counts[value]
        if lower is None and passed > (total - 1) // 2:
            lower = value
        if lower is not None and passed > total // 2:
            return value if total % 2 else (lower + value) / 2
    raise AssertionError("unreachable")


def _validate(work: dict[str, Any]) -> None:
    if not isinstance(work, dict) or work.keys() != KEYS:
        raise ValueError("unexpected record schema")
    key, doi, year = work["id"], work["doi"], work["year"]
    if not isinstance(key, str) or not WORK_ID.fullmatch(key):
        raise ValueError("invalid work ID")
    if type(year) is not int or not 1800 <= year <= 2026:
        raise ValueError("year outside import windows")
    if not isinstance(doi, str) or (
        doi and (doi != doi.lower() or not re.fullmatch(r"10\.[0-9]{4,9}/\S+", doi))
    ):
        raise ValueError("invalid normalized DOI")
    url = (
        "https://doi.org/" + quote(doi, safe="/:;()")
        if doi
        else f"https://openalex.org/{key}"
    )
    if work["url"] != url or work["source"] != "OpenAlex":
        raise ValueError("inconsistent source or URL")
    for name in ("title", "field", "venue"):
        value = work[name]
        if name == "venue" and value == "":
            continue
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"invalid {name}")
    for name in ("authors", "keywords"):
        values = work[name]
        if not isinstance(values, list) or not all(
            isinstance(v, str) and v.strip() for v in values
        ):
            raise ValueError(f"invalid {name}")
    cites, oa = work["citations"], work["openAccess"]
    if cites is not None and (type(cites) is not int or not 0 <= cites < 2**63):
        raise ValueError("invalid citation count")
    if oa is not None and not isinstance(oa, bool):
        raise ValueError("invalid openAccess flag")
    refs = work["references"]
    if (
        not isinstance(refs, list)
        or not all(isinstance(r, str) and WORK_ID.fullmatch(r) for r in refs)
        or key in refs
        or len(set(refs)) != len(refs)
    ):
        raise ValueError("invalid, self or duplicate reference")


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _scan(
    stream: BinaryIO | lzma.LZMAFile, base: tuple[int, str] | None
) -> tuple[_Works, str]:
    works = _Works()
    dois: set[str] = set()
    digest = hashlib.sha256()
    for number, line in enumerate(stream, 1):
        digest.update(line)
        try:
            if base and number == base[0] and digest.hexdigest() != base[1]:
                raise ValueError("snapshot base SHA-256 mismatch")
            work = json.loads(line.decode("utf-8"), object_pairs_hook=_unique_keys)
            _validate(work)
            if work["id"] in works.positions:
                raise ValueError("duplicate work ID")
            works.add(work["id"], work["year"], work["citations"])
            if doi := work["doi"]:
                if doi in dois:
                    raise ValueError("duplicate DOI")
                dois.add(doi)
        except ValueError as exc:
            raise ValueError(f"line {number}: {exc}") from exc
    if not works.positions:
        raise ValueError("empty corpus")
    return works, digest.hexdigest()


def _profile(stream: BinaryIO | lzma.LZMAFile, works: _Works) -> dict[str, Any]:
    totals: Counter[str] = Counter()
    years: Counter[str] = Counter()
    by_field: dict[str, Counter[str]] = defaultdict(Counter)
    by_doi: dict[str, Counter[str]] = defaultdict(Counter)
    by_window = {w: Counter[str]() for w in WINDOWS}
    fields = {w: Counter[str]() for w in WINDOWS}
    citations = {w: Counter[int]() for w in WINDOWS}
    titles = _TitleGroups()
    find, incoming, published = works.positions.get, works.incoming, works.years
    later: Counter[int] = Counter()
    for line in stream:
        row = json.loads(line)
        year, field = row["year"], row["field"]
        window = (
            WINDOWS[0] if year <= 2019 else WINDOWS[1] if year <= 2023 else WINDOWS[2]
        )
        years[str(year)] += 1
        fields[window][field] += 1
        titles.add(row["title"], year)
        if row["citations"] is not None:
            citations[window][row["citations"]] += 1
        local_links = 0
        # The first pass rejected duplicate references and self-links.
        for key in row["references"]:
            target = find(key)
            if target is None:
                continue
            local_links += 1
            incoming[target] += 1
            gap = published[target] - year
            if gap > 0:
                later[gap] += 1
        if local_links:
            works.has_local_reference[works.positions[row["id"]]] = True
        counts = {
            "works": 1,
            "with_doi": bool(row["doi"]),
            "open_access": row["openAccess"] is True,
            "unknown_access": row["openAccess"] is None,
            "unknown_citations": row["citations"] is None,
            "uncited": row["citations"] == 0,
            "without_authors": not row["authors"],
            "without_venue": not row["venue"],
            "without_keywords": not row["keywords"],
            "without_references": not row["references"],
            "only_external_references": bool(row["references"]) and not local_links,
            "references": len(row["references"]),
            "local_links": local_links,
            "with_local_references": bool(local_links),
        }
        doi_group = "present" if row["doi"] else "absent"
        for group in (totals, by_field[field], by_window[window], by_doi[doi_group]):
            for name, count in counts.items():
                group[name] += count

    return {
        "totals": totals,
        "years": years,
        "by_field": by_field,
        "by_doi": by_doi,
        "by_window": {
            w: {
                **by_window[w],
                "fields": fields[w],
                "median_citations": _median(citations[w]),
            }
            for w in WINDOWS
        },
        "locally_cited": sum(n > 0 for n in incoming),
        "isolated": sum(
            not n and not linked
            for n, linked in zip(incoming, works.has_local_reference, strict=True)
        ),
        "citation_diagnostics": {
            "later_target_links": sum(later.values()),
            "exactly_1_year_later": later[1],
            "at_least_5_years_later": sum(n for gap, n in later.items() if gap >= 5),
            "at_least_10_years_later": sum(n for gap, n in later.items() if gap >= 10),
            "max_gap_years": max(later, default=0),
            "works_above_global_count": sum(
                0 <= known < n
                for known, n in zip(works.citations, incoming, strict=True)
            ),
        },
        "works_sharing_title_and_year": titles.shared(),
    }


def _snapshot_base(manifest: dict[str, Any]) -> tuple[int, str]:
    """Reconcile the supplement counts and identify the original export prefix."""
    try:
        snapshot, totals = manifest["snapshot"], manifest["totals"]
        keys = ("added", "filtered", "duplicates", "invalid")
        for part in snapshot["shards"]:
            if part["received"] != sum(part[k] for k in keys):
                raise ValueError("snapshot mismatch: input rows")
        for key in keys:
            if totals[key] != sum(part[key] for part in snapshot["shards"]):
                raise ValueError(f"snapshot mismatch: {key}")
        for key in ("types", "languages"):
            if totals["added"] != sum(snapshot[key].values()):
                raise ValueError(f"snapshot mismatch: {key}")
        if not 0 < totals["added"] < totals["works"]:
            raise ValueError("invalid number of snapshot additions")
        return totals["works"] - totals["added"], manifest["base"]["sha256"]
    except (KeyError, AttributeError, TypeError) as exc:
        raise ValueError("invalid snapshot provenance") from exc


def open_export(path: Path) -> BinaryIO | lzma.LZMAFile:
    """Read either export format without extracting a second copy to disk."""
    if path.suffix == ".xz":
        return lzma.open(path, "rb")
    return path.open("rb")


def inspect_export(path: Path, base: tuple[int, str] | None = None) -> dict[str, Any]:
    """Hash the uncompressed JSONL and resolve forward links in a second pass."""
    with open_export(path) as stream:
        works, digest = _scan(stream, base)
        stream.seek(0)
        report = _profile(stream, works)
    return {"file": path.name, "sha256": digest, **report}


def audit(path: Path) -> dict[str, Any]:
    """Validate both artifacts, resolving forward links without storing every edge."""
    stem = path.with_suffix("") if path.suffix == ".xz" else path
    manifest = json.loads(
        stem.with_suffix(".manifest.json").read_text("utf-8"),
        object_pairs_hook=_unique_keys,
    )
    if not isinstance(manifest, dict):
        raise ValueError("invalid manifest")
    base = _snapshot_base(manifest) if path.name in SUPPLEMENTED else None
    report = inspect_export(path, base)

    expected = {
        "schema_version": 1,
        "source": "https://api.openalex.org/works",
        "license": "CC0-1.0",
        "file": path.name,
        "sha256": report["sha256"],
        "years": report["years"],
        "fields": {k: v["works"] for k, v in report["by_field"].items()},
    }
    if path.name in ("sample.jsonl", "works.jsonl", *SUPPLEMENTED):
        expected["sample"] = path.name == "sample.jsonl"
    if path.name in (*SUPPLEMENTED, "catalog.jsonl.xz"):
        expected["source"] = "https://openalex.org/"
    if path.name == "catalog.jsonl.xz":
        expected["reference_scope"] = "local"
        if report["totals"]["local_links"] != report["totals"]["references"]:
            raise ValueError("compact catalog contains external references")
        quotas = manifest.get("per_field")
        if not isinstance(quotas, dict) or set(quotas) != set(WINDOWS):
            raise ValueError("invalid field quotas")
        for window, counts in report["by_window"].items():
            quota = quotas[window]
            if (
                type(quota) is not int
                or len(counts["fields"]) != 26
                or set(counts["fields"].values()) != {quota}
            ):
                raise ValueError(f"field quota mismatch in {window}")
        if any(
            set(window["fields"]) != set(report["by_field"])
            for window in report["by_window"].values()
        ):
            raise ValueError("inconsistent compact catalog fields")
    for key, value in expected.items():
        if manifest.get(key) != value:
            raise ValueError(f"manifest mismatch: {key}")
    totals = manifest.get("totals")
    if not isinstance(totals, dict) or any(
        type(n) is not int or n < 0 for n in totals.values()
    ):
        raise ValueError("invalid manifest totals")
    for key in (
        "works",
        "with_doi",
        "open_access",
        "references",
        "without_authors",
        "without_venue",
        "without_references",
    ):
        if totals.get(key) != report["totals"][key]:
            raise ValueError(f"manifest mismatch: totals.{key}")
    accounted = sum(
        totals.get(k, 0)
        for k in ("works", "duplicates", "invalid", "outside_sample", "filtered")
    )
    if totals.get("received") != accounted:
        raise ValueError("manifest mismatch: totals.received")
    if path.name == "catalog.jsonl.xz" and any(
        totals.get(key) != value for key, value in report["totals"].items()
    ):
        raise ValueError("compact catalog totals mismatch")
    return report


def main() -> None:
    """Emit deterministic JSON and fail CI on drift or a coverage regression."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "path",
        nargs="?",
        type=Path,
        default=SAMPLE,
        help="JSONL export beside its manifest (default: sample.jsonl)",
    )
    parser.add_argument(
        "--min-works", type=int, default=1, help="Minimum number of distinct works"
    )
    parser.add_argument(
        "--min-local-links",
        type=int,
        default=0,
        help="Minimum directed links with both endpoints in this export",
    )
    args = parser.parse_args()
    if args.min_works < 0 or args.min_local_links < 0:
        parser.error("minimum counts must be nonnegative")
    try:
        report = audit(args.path)
        for window, data in report["by_window"].items():
            if len(data["fields"]) != 26 or len(report["by_field"]) != 26:
                raise ValueError(f"expected all 26 fields in {window}")
        for key, minimum in (
            ("works", args.min_works),
            ("local_links", args.min_local_links),
        ):
            actual = report["totals"][key]
            if actual < minimum:
                raise ValueError(f"{key}: {actual} below minimum {minimum}")
    except (OSError, ValueError, EOFError, lzma.LZMAError) as exc:
        parser.exit(1, f"{args.path}: {exc}\n")
    json.dump(report, sys.stdout, sort_keys=True, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
