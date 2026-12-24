"""Measure local citation coverage by primary field, publication window and DOI."""

import argparse
import csv
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

if TYPE_CHECKING or __package__:
    from scripts import audit_corpus
else:
    import audit_corpus


@dataclass
class Coverage:
    """Count works and directed references in one disjoint group."""

    field: str
    window: str
    doi: str
    works: int = 0
    without_references: int = 0
    only_external_references: int = 0
    with_local_references: int = 0
    locally_cited: int = 0
    isolated: int = 0
    isolated_without_references: int = 0
    references: int = 0
    intra_field_links: int = 0
    inter_field_links: int = 0

    @property
    def local_links(self) -> int:
        """Count local outbound links, including those to other windows."""
        return self.intra_field_links + self.inter_field_links

    def row(self) -> dict[str, str | int]:
        """Include exact denominators and leave undefined percentages blank."""
        return {
            **asdict(self),
            "local_links": self.local_links,
            "local_reference_pct": _percent(self.local_links, self.references),
            "inter_field_pct": _percent(self.inter_field_links, self.local_links),
            "isolated_pct": _percent(self.isolated, self.works),
        }


def _percent(count: int, total: int) -> str:
    return f"{100 * count / total:.2f}" if total else ""


def _window(year: int) -> str:
    early, middle, late = audit_corpus.WINDOWS
    return early if year <= 2019 else middle if year <= 2023 else late


def coverage(path: Path, fields: list[str]) -> list[Coverage]:
    """Resolve references in an audited export without storing the edges."""
    groups = {
        (field, window, doi): Coverage(field, window, doi)
        for field in sorted(fields)
        for window in audit_corpus.WINDOWS
        for doi in ("present", "absent")
    }
    by_id: dict[str, Coverage] = {}
    incoming: set[str] = set()
    no_local_targets: dict[str, bool] = {}
    with audit_corpus.open_export(path) as stream:
        for line in stream:
            work = json.loads(line)
            doi = "present" if work["doi"] else "absent"
            group = groups[work["field"], _window(work["year"]), doi]
            by_id[work["id"]] = group
            group.works += 1

        stream.seek(0)
        for line in stream:
            work = json.loads(line)
            key, refs = work["id"], work["references"]
            group = by_id[key]
            group.references += len(refs)
            has_local = False
            for ref in refs:
                target = by_id.get(ref)
                if target is None:
                    continue
                has_local = True
                incoming.add(ref)
                if target.field == group.field:
                    group.intra_field_links += 1
                else:
                    group.inter_field_links += 1
            if has_local:
                group.with_local_references += 1
            else:
                no_local_targets[key] = not refs
                if refs:
                    group.only_external_references += 1
                else:
                    group.without_references += 1

    for key in incoming:
        by_id[key].locally_cited += 1
    for key, no_refs in no_local_targets.items():
        if key not in incoming:
            group = by_id[key]
            group.isolated += 1
            group.isolated_without_references += no_refs
    return list(groups.values())


def write_csv(path: Path, output: TextIO) -> None:
    """Validate the source and reconcile graph totals before emitting any rows."""
    report = audit_corpus.audit(path)
    if len(report["by_field"]) != 26:
        raise ValueError("expected 26 primary fields")
    groups = coverage(path, list(report["by_field"]))
    totals = report["totals"]
    if (
        sum(g.works for g in groups) != totals["works"]
        or sum(g.references for g in groups) != totals["references"]
        or sum(g.local_links for g in groups) != totals["local_links"]
        or sum(g.locally_cited for g in groups) != report["locally_cited"]
        or sum(g.isolated for g in groups) != report["isolated"]
    ):
        raise ValueError("field totals disagree with corpus audit")
    writer = csv.DictWriter(
        output, fieldnames=list(groups[0].row()), lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(group.row() for group in groups)


def main() -> None:
    """Write a deterministic field coverage CSV to stdout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=audit_corpus.SAMPLE)
    args = parser.parse_args()
    try:
        write_csv(args.path, sys.stdout)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{args.path}: {exc}\n")


if __name__ == "__main__":
    main()
