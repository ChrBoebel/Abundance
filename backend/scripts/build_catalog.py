"""Build the field-balanced, offline catalog from the local OpenAlex exports."""

from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import sys
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING or __package__:
    from scripts import audit_corpus
else:
    import audit_corpus

QUOTAS = dict(zip(audit_corpus.WINDOWS, (300, 300, 400), strict=True))
PER_DOI_GROUP = 25


class Candidate(NamedTuple):
    """Keep only the features needed to choose records in one field and window."""

    tag: bytes
    key: str
    cited_by_seeds: int
    cites_seeds: int
    has_doi: bool


def select_group(
    candidates: list[Candidate],
    seeds: set[str],
    citers: set[str],
    limit: int,
    per_doi_group: int = PER_DOI_GROUP,
) -> set[str]:
    """Reserve variety before prioritizing the citation neighborhood of the sample."""
    selected = {c.key for c in candidates if c.key in seeds}
    for status in (True, False):
        group = sorted(c for c in candidates if c.has_doi == status)
        if len(group) < per_doi_group:
            raise ValueError(f"Too few works with DOI status {status}")
        selected.update(c.key for c in group[:per_doi_group])
    if len(selected) > limit or len(candidates) < limit:
        raise ValueError("Field and window cannot meet the requested quota")

    def priority(c: Candidate) -> tuple[bool, bool, int, int, bytes, str]:
        return (
            c.key not in citers,
            not c.cited_by_seeds,
            -c.cited_by_seeds,
            -c.cites_seeds,
            c.tag,
            c.key,
        )

    rest = sorted((c for c in candidates if c.key not in selected), key=priority)
    selected.update(c.key for c in rest[: limit - len(selected)])
    return selected


def select(sample: Path, source: Path, expected: str) -> set[str]:
    """Rank without loading all the publication payloads or the full graph."""
    with sample.open("rb") as stream:
        seeds = {row["id"]: row for row in map(json.loads, stream)}
    references = Counter(ref for row in seeds.values() for ref in row["references"])
    groups: dict[tuple[str, str], list[Candidate]] = defaultdict(list)
    best_citers: dict[str, tuple[int, bytes, str]] = {}
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        for line in stream:
            digest.update(line)
            row = json.loads(line)
            key, year = row["id"], row["year"]
            if key in seeds and row != seeds[key]:
                raise ValueError("Sample differs from the extended export")
            window = audit_corpus.WINDOWS[
                0 if year <= 2019 else 1 if year <= 2023 else 2
            ]
            tag = hashlib.sha256(key.encode("ascii")).digest()[:12]
            targets = seeds.keys() & row["references"]
            for target in targets:
                choice = (-len(targets), tag, key)
                if target not in best_citers or choice < best_citers[target]:
                    best_citers[target] = choice
            groups[row["field"], window].append(
                Candidate(tag, key, references[key], len(targets), bool(row["doi"]))
            )
    if digest.hexdigest() != expected:
        raise ValueError("Extended export checksum mismatch")

    seed_ids = set(seeds)
    citers = {choice[2] for choice in best_citers.values()}
    selected: set[str] = set()
    for (_, window), candidates in groups.items():
        selected.update(select_group(candidates, seed_ids, citers, QUOTAS[window]))
    if not seed_ids.issubset(selected) or len(selected) != 26 * sum(QUOTAS.values()):
        raise ValueError("Incomplete fields, duplicate IDs or missing sample records")
    return selected


def project(source: Path, expected: str, selected: set[str], output: Path) -> int:
    """Keep selected records in source order and retain only resolvable references."""
    digest = hashlib.sha256()
    references = 0
    with source.open("rb") as stream, lzma.open(output, "wb", preset=6) as target:
        for line in stream:
            digest.update(line)
            row = json.loads(line)
            if row["id"] not in selected:
                continue
            references += len(row["references"])
            row["references"] = [ref for ref in row["references"] if ref in selected]
            target.write(
                (
                    json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
                ).encode()
            )
    if digest.hexdigest() != expected:
        raise ValueError("Extended export changed during selection")
    return references


def build(data: Path, destination: Path) -> None:
    """Stage both artifacts and publish only after validating the result."""
    sample, source = data / "sample.jsonl", data / "extended.jsonl"
    small = audit_corpus.audit(sample)
    base = json.loads(source.with_suffix(".manifest.json").read_text("utf-8"))
    digest = base["sha256"]
    selected = select(sample, source, digest)
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination, suffix=".tmp") as tmp:
        output = Path(tmp) / "catalog.jsonl.xz"
        references = project(source, digest, selected, output)
        if hashlib.sha256(sample.read_bytes()).hexdigest() != small["sha256"]:
            raise ValueError("Sample changed during selection")
        report = audit_corpus.inspect_export(output)
        if report["totals"]["works"] != len(selected):
            raise ValueError("Incomplete catalog")
        received = base["totals"]["works"]
        summary = {
            "schema_version": 1,
            "source": "https://openalex.org/",
            "license": "CC0-1.0",
            "file": output.name,
            "sha256": report["sha256"],
            "inputs": {sample.name: small["sha256"], source.name: digest},
            "selection": "seed-neighborhood-v1",
            "per_field": QUOTAS,
            "per_doi_group": PER_DOI_GROUP,
            "reference_scope": "local",
            "selected_references_before_projection": references,
            "fields": {k: v["works"] for k, v in report["by_field"].items()},
            "years": report["years"],
            "totals": {
                **report["totals"],
                "received": received,
                "filtered": received - len(selected),
            },
        }
        manifest = output.with_name("catalog.manifest.json")
        manifest.write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n", "utf-8"
        )
        audit_corpus.audit(output)
        for file in (output, manifest):
            file.replace(destination / file.name)


def main() -> None:
    """Prepare a compact offline catalog without network access."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=audit_corpus.SAMPLE.parent)
    parser.add_argument("--output", type=Path, help="Defaults to the data directory")
    args = parser.parse_args()
    try:
        build(args.data, args.output or args.data)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Could not build the catalog: {exc}\n")
    sys.stdout.write("Wrote catalog.jsonl.xz and catalog.manifest.json\n")


if __name__ == "__main__":
    main()
