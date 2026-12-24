"""Build the larger optional catalog and abstract corpus from additional pinned files."""

import argparse
import hashlib
import json
import logging
import os
import re
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any, BinaryIO

if TYPE_CHECKING or __package__:
    from scripts import build_rag_corpus as rag
    from scripts import extend_snapshot as snapshot
    from scripts import ingest_openalex as api
else:
    import build_rag_corpus as rag
    import extend_snapshot as snapshot
    import ingest_openalex as api

PINS = Path(__file__).with_name("atlas-shards.json")
REPORT = Path(__file__).resolve().parents[2] / "docs/quality/rag-atlas.json"
NAME = "atlas.jsonl"
NOTE = (
    "Builds contact no service unless --download is given. The project never activates or "
    "distributes the abstracts. Before connecting them to an external model provider, operators "
    "must review the terms that apply to that use. License labels repeat OpenAlex metadata and "
    "are not a rights clearance."
)
WORKERS = 4
BATCH = 2048


def load_pins(path: Path) -> tuple[snapshot.Shard, ...]:
    """Return the built-in files first, followed by validated pins in file order."""
    rows = json.loads(path.read_text("utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{path.name} must contain a nonempty list of pins")
    shards = list(snapshot.SHARDS)
    for number, row in enumerate(rows, 1):
        # Dates and parts become file names, so their exact form matters.
        if (
            not isinstance(row, dict)
            or row.keys() != {"date", "part", "size", "sha256"}
            or not all(isinstance(row[key], str) for key in ("date", "part", "sha256"))
            or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", row["date"])
            or not re.fullmatch(r"[0-9]{4}", row["part"])
            or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"])
            or type(row["size"]) is not int
            or row["size"] <= 0
        ):
            raise ValueError(f"{path.name}: invalid pin {number}")
        shard = snapshot.Shard(**row)
        if any(shard.name == s.name or shard.sha256 == s.sha256 for s in shards):
            raise ValueError(f"{path.name}: pin {number} repeats {shard.name}")
        shards.append(shard)
    return tuple(shards)


def _prepare(
    cache: Path, shards: tuple[snapshot.Shard, ...], download: bool
) -> list[tuple[snapshot.Shard, Path]]:
    missing = [shard.name for shard in shards if not (cache / shard.name).is_file()]
    if missing and not download:
        # Report all gaps before hashing many gigabytes.
        raise FileNotFoundError(
            f"Missing {len(missing)} files in {cache}. Use --download to populate"
            f" the cache. First missing files: {', '.join(missing[:5])}"
        )
    logging.info("Verifying %d files, %d to download", len(shards), len(missing))
    pool = ThreadPoolExecutor(max_workers=WORKERS)
    try:
        jobs = [pool.submit(snapshot.prepare, cache, s, download) for s in shards]
        return [(shard, job.result()) for shard, job in zip(shards, jobs, strict=True)]
    finally:
        pool.shutdown(cancel_futures=True)


def _guard(paths: tuple[Path, ...], replace: bool) -> None:
    existing = [str(path) for path in paths if path.exists()]
    if existing and not replace:
        raise FileExistsError(f"Use --replace to rebuild {', '.join(existing)}")


def build_catalog(
    data: Path, cache: Path, pins: Path, download: bool = False, replace: bool = False
) -> dict[str, Any]:
    """Merge the API export with all pinned files and leave other exports alone."""
    output = data / NAME
    _guard((output, output.with_suffix(".manifest.json")), replace)
    shards = load_pins(pins)
    base = snapshot.find_base(data)
    files = _prepare(cache, shards, download)
    summary = snapshot.publish(base, files, NAME, allow_empty=True)
    for part in summary["snapshot"]["shards"]:
        if not part["added"]:
            logging.warning("No usable additions from %s", part["url"])
    return summary


class _Spool:
    """Keep JSON records on disk and only their locations in memory."""

    def __init__(self, stream: BinaryIO) -> None:
        self.stream = stream
        self.places: dict[str, tuple[int, int]] = {}

    def add(self, key: str, value: Any) -> None:
        line = json.dumps(value, ensure_ascii=False).encode()
        self.places[key] = (self.stream.seek(0, os.SEEK_END), len(line))
        self.stream.write(line)

    def get(self, key: str) -> Any:
        offset, length = self.places[key]
        self.stream.seek(offset)
        return json.loads(self.stream.read(length))

    def __iter__(self) -> Iterator[Any]:
        for key in sorted(self.places, key=lambda key: int(key[1:])):
            yield self.get(key)


def _collect(
    files: list[tuple[snapshot.Shard, Path]], rows: _Spool
) -> tuple[Counter[str], int]:
    """Spool eligible rows one file at a time, keeping the first of each work."""
    funnel: Counter[str] = Counter()
    repeated = 0
    for shard, path in files:
        found, counts = rag.select([path])
        funnel.update(counts)
        for key, row in found.items():
            if key in rows.places:
                repeated += 1
            else:
                rows.add(key, row)
        logging.info("%s: %d abstract candidates", shard.name, len(found))
    return funnel, repeated


def _review(
    catalog: Path, rows: _Spool, accepted: _Spool, copies: Counter[bytes]
) -> tuple[Counter[str], int]:
    """Join candidates with the catalog and check them in bounded batches."""
    rejected: Counter[str] = Counter()
    total = 0
    works = rag.read_catalog(catalog, rows.places)
    with ProcessPoolExecutor(max_workers=min(WORKERS, os.cpu_count() or 1)) as pool:
        while batch := [(rows.get(w["id"]), w) for w in islice(works, BATCH)]:
            total += len(batch)
            results = pool.map(rag.assess_pair, batch, chunksize=128)
            for (row, work), (reason, text, repairs) in zip(
                batch, results, strict=True
            ):
                if reason:
                    rejected[reason] += 1
                    continue
                copies[rag.fingerprint(text)] += 1
                document = rag.make_document(work, text)
                accepted.add(work["id"], (document, row["type"], sorted(repairs)))
    return rejected, total


def build_abstracts(
    data: Path,
    cache: Path,
    pins: Path,
    report: Path,
    download: bool = False,
    replace: bool = False,
) -> dict[str, Any]:
    """Apply the abstract corpus rules to the atlas while spooling text to disk."""
    target = data / "rag" / NAME
    _guard((target,), replace)
    shards = load_pins(pins)
    snapshot.find_base(data)
    import duckdb

    catalog = data / NAME
    manifest = json.loads(catalog.with_suffix(".manifest.json").read_text("utf-8"))
    if [part["sha256"] for part in manifest["snapshot"]["shards"]] != [
        shard.sha256 for shard in shards
    ]:
        raise ValueError("The atlas catalog was built from different pins")
    files = _prepare(cache, shards, download)
    target.parent.mkdir(exist_ok=True)
    report.parent.mkdir(parents=True, exist_ok=True)
    copies: Counter[bytes] = Counter()
    duplicates: Counter[str] = Counter()
    digest = hashlib.sha256()
    with (
        TemporaryDirectory(dir=cache, suffix=".tmp") as spool,
        TemporaryDirectory(dir=target.parent, suffix=".tmp") as tmp,
        TemporaryDirectory(dir=report.parent, suffix=".tmp") as notes,
        (Path(spool) / "rows").open("w+b") as row_file,
        (Path(spool) / "accepted").open("w+b") as accepted_file,
    ):
        rows, accepted = _Spool(row_file), _Spool(accepted_file)
        funnel, repeated = _collect(files, rows)
        rejected, funnel["in_atlas_catalog"] = _review(catalog, rows, accepted, copies)
        if repeated:
            duplicates["repeated_id"] = repeated
        # Only the reasons stay in memory. The second pass writes the retained text.
        dropped = {
            item["id"]: reason
            for item, reason in rag.mark_duplicates((e[0] for e in accepted), copies)
            if reason
        }
        duplicates.update(dropped.values())
        output = Path(tmp) / NAME
        with output.open("wb") as stream:

            def retained() -> Iterator[tuple[dict[str, Any], str, list[str]]]:
                for item, kind, repairs in accepted:
                    if item["id"] not in dropped:
                        line = rag.encode(item)
                        stream.write(line)
                        digest.update(line)
                        yield item, kind, repairs

            summary = rag.describe(retained())
        summary |= {
            "schema_version": 1,
            "file": NAME,
            "sha256": digest.hexdigest(),
            "bytes": output.stat().st_size,
            "duckdb": duckdb.__version__,
            "inputs": {
                "catalog_sha256": manifest["sha256"],
                "revision": snapshot.REVISION,
                "shards": {shard.name: shard.sha256 for shard in shards},
            },
            "funnel": funnel,
            "rejected": rejected,
            "duplicates_removed": duplicates,
        }
        draft = Path(notes) / report.name
        draft.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", "utf-8")
        output.replace(target)
        draft.replace(report)
    logging.info("rag/%s: %d abstracts", NAME, summary["documents"])
    return summary


def main() -> None:
    """Run one build stage offline unless downloading is requested explicitly."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", type=Path, default=api.DATA)
    common.add_argument("--cache-dir", type=Path, default=snapshot.CACHE)
    common.add_argument("--pins", type=Path, default=PINS)
    common.add_argument(
        "--download", action="store_true", help="Download missing pinned files"
    )
    common.add_argument(
        "--replace", action="store_true", help="Rebuild an existing atlas output"
    )
    parser = argparse.ArgumentParser(description=__doc__)
    stages = parser.add_subparsers(dest="stage", required=True)
    stages.add_parser("catalog", parents=[common], help="Write atlas.jsonl")
    abstracts = stages.add_parser(
        "abstracts", parents=[common], help="Write rag/atlas.jsonl", epilog=NOTE
    )
    abstracts.add_argument("--report", type=Path, default=REPORT)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    paths = (args.data_dir, args.cache_dir, args.pins)
    try:
        if args.stage == "catalog":
            build_catalog(*paths, args.download, args.replace)
        else:
            build_abstracts(*paths, args.report, args.download, args.replace)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
