"""Pack the pinned Retraction Watch export into the small DOI list shipped with the package."""

import argparse
import csv
import json
import lzma
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from typing import Any

from abundance_research.domain import PublicationStatus
from abundance_research.publication_notices import CODES, DOUBTS, RESOURCE, SCHEMA
from scripts.audit_notices import SHA256, STATUS, Notices, describe, read_notices

TARGET = Path(__file__).resolve().parents[1] / "src/abundance_research/resources" / RESOURCE
AS_OF = "2026-12-23"
_CODE = {status.value: code for code, status in CODES.items()}


def _line(work: dict[str, Any]) -> str:
    """Keep DOI, status, date, notice DOI and doubts. Nothing else leaves the export."""
    status = work["status"] or PublicationStatus.UNCLEAR.value
    # The notice behind the status is the one of the same type and day.
    links = [
        item["doi"]
        for item in work["notices"]
        if STATUS[item["type"]] == status and item["date"] == work["status_date"] and item["doi"]
    ]
    notice = min(links, default="")
    return "\t".join(
        [
            work["doi"],
            _CODE[status],
            work["status_date"] or "",
            "=" if notice == work["doi"] else notice,
            "".join(sorted(DOUBTS[doubt] for doubt in work["uncertain"])),
        ]
    )


def pack(notices: Notices, as_of: str) -> tuple[bytes, dict[str, Any]]:
    """Return the packed list and a summary. The same input gives the same bytes."""
    works = [describe(doi, notices) for doi in sorted(notices.by_original)]
    header = {
        "as_of": as_of,
        "license": "CC0-1.0",
        "schema": SCHEMA,
        "source": notices.summary["url"],
        "source_sha256": notices.summary["sha256"],
        "works": len(works),
    }
    lines = [json.dumps(header, sort_keys=True), *map(_line, works)]
    content = ("\n".join(lines) + "\n").encode("ascii")
    packed = lzma.compress(content, preset=9 | lzma.PRESET_EXTREME)
    return packed, {
        "as_of": as_of,
        "works": len(works),
        "status": Counter(work["status"] or "unclear" for work in works),
        "uncertain": Counter(doubt for work in works for doubt in work["uncertain"]),
        "content_sha256": sha256(content).hexdigest(),
        "file_sha256": sha256(packed).hexdigest(),
        "bytes": len(packed),
    }


def main() -> None:
    """Build the list and print the hash to pin in `publication_notices.py`."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notices", type=Path, help="Local Retraction Watch CSV")
    parser.add_argument("--output", type=Path, default=TARGET)
    parser.add_argument("--sha256", default=SHA256, help="Expected hash of another CSV release")
    parser.add_argument("--as-of", help=f"Date of that release, {AS_OF} for the pinned one")
    args = parser.parse_args()
    if args.sha256 != SHA256 and not args.as_of:
        parser.error("Another release needs its own --as-of date")
    try:
        packed, summary = pack(read_notices(args.notices, args.sha256), args.as_of or AS_OF)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(packed)
    except (OSError, ValueError, csv.Error) as exc:
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else exc
        parser.exit(1, f"{reason}\n")
    json.dump(summary, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
