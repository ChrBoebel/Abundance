"""Extend the local API export with three pinned OpenAlex snapshot files."""

import argparse
import hashlib
import json
import logging
import re
import shutil
from collections import Counter
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any
from urllib.request import urlopen

if TYPE_CHECKING or __package__:
    from scripts import ingest_openalex as api
else:
    import ingest_openalex as api

MIRROR = "https://huggingface.co/datasets/hashassemble/openalex-snapshot-2026-10-16"
REVISION = "8eb855a6543d1aff38d1e6bb906f481406e1125b"
CACHE = Path.home() / ".cache/abundance/openalex-20261016"


@dataclass(frozen=True)
class Shard:
    """Pin one Parquet file by partition, index, length and LFS content digest."""

    date: str
    part: str
    size: int
    sha256: str

    @property
    def name(self) -> str:
        """Return the flat local cache name."""
        return f"{self.date}-{self.part}.parquet"

    @property
    def url(self) -> str:
        """Resolve the immutable revision on the public mirror."""
        return f"{MIRROR}/resolve/{REVISION}/data/parquet/works/updated_date={self.date}/part_{self.part}.parquet"


SHARDS = (
    Shard(
        "2026-10-14",
        "0017",
        752552172,
        "6057ba1bdc974db0be60134b2954f01b967364d9d549ab27d473da692e912fe9",
    ),
    Shard(
        "2026-10-14",
        "0077",
        750599873,
        "fb7fef420e6934c2079c0bee16a4ced105071a46a34967f4975b38a16200ac8d",
    ),
    Shard(
        "2026-10-12",
        "0032",
        583970341,
        "95cff3dd9bd57f10a37ee4a9dc4d19825bd7b9a4e1fc26702822a8c36d0ed47b",
    ),
)

# Match the normalizer's input shape and project only the bibliographic fields.
QUERY = """
SELECT id, doi, title, publication_year, cited_by_count, referenced_works,
       {display_name: primary_topic.display_name,
        field: {display_name: primary_topic.field.display_name},
        subfield: {display_name: primary_topic.subfield.display_name}} AS primary_topic,
       {source: {display_name: primary_location.source.display_name}} AS primary_location,
       {is_oa: open_access.is_oa} AS open_access,
       list_transform(authorships, a -> {author: {display_name: a.author.display_name}}) AS authorships,
       type, language
FROM read_parquet(?)
WHERE is_xpac IS FALSE AND is_retracted IS FALSE AND is_paratext IS FALSE
  AND type IN ('article', 'book', 'review', 'preprint', 'conference-paper')
  AND publication_year BETWEEN 1800 AND 2026
  AND length(trim(title)) > 0 AND length(authorships) > 0
  AND length(trim(primary_topic.field.display_name)) > 0
  AND (doi IS NOT NULL OR primary_location.source.display_name IS NOT NULL)
"""
UNKNOWN = {
    "unknown",
    "unknown author",
    "anonymous",
    "anon",
    "anon.",
    "n/a",
    "nan",
    "[anonymous]",
}
UNTITLED = {
    "untitled",
    "[untitled]",
    "no title",
    "title",
    "title page",
    "table of contents",
    "front matter",
    "abstracts",
    "references",
}
NOTICE = re.compile(
    r"^(?:retracted|withdrawn|retraction|erratum|corrigendum)\b|^correction\s*:", re.I
)


def _verify(path: Path, shard: Shard) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    if path.stat().st_size != shard.size or digest.hexdigest() != shard.sha256:
        raise ValueError(f"Unexpected length or SHA-256 for {shard.name}")


def prepare(cache: Path, shard: Shard, download: bool) -> Path:
    """Verify cached bytes and publish only complete, verified downloads."""
    path = cache / shard.name
    if path.exists():
        _verify(path, shard)
    elif not download:
        raise FileNotFoundError(
            f"Missing {path}. Use --download to populate the cache."
        )
    else:
        cache.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=cache) as tmp:
            temp = Path(tmp) / shard.name
            with urlopen(shard.url, timeout=120) as source, temp.open("wb") as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
            _verify(temp, shard)
            temp.replace(path)
    return path


def _usable(text: str) -> bool:
    return text.casefold() not in UNKNOWN and any(c.isalpha() for c in text)


def _work(row: dict[str, Any]) -> dict[str, Any] | None:
    work = api.normalize(row)
    if not work:
        return None
    title = work["title"]
    work["authors"] = [name for name in work["authors"] if _usable(name)]
    if (
        not work["authors"]
        or not (work["doi"] or work["venue"])
        or not _usable(title)
        or title.casefold() in UNTITLED
        or NOTICE.match(title)
    ):
        return None
    return work


def _write(
    base: Path, output: Path, files: list[tuple[Shard, Path]], allow_empty: bool = False
) -> dict[str, Any]:
    import duckdb

    original = json.loads(base.with_suffix(".manifest.json").read_text("utf-8"))
    ids: set[str] = set()
    dois: set[str] = set()
    digest = hashlib.sha256()
    fields: Counter[str] = Counter()
    years: Counter[int] = Counter()
    totals: Counter[str] = Counter()
    languages: Counter[str] = Counter()
    types: Counter[str] = Counter()
    parts = []

    def append(work: dict[str, Any], line: bytes | None = None) -> bool:
        key, doi = work["id"], work["doi"]
        if key in ids or (doi and doi in dois):
            return False
        ids.add(key)
        if doi:
            dois.add(doi)
        if line is None:
            line = (
                json.dumps(work, ensure_ascii=False, separators=(",", ":")) + "\n"
            ).encode()
        target.write(line)
        digest.update(line)
        fields[work["field"]] += 1
        years[work["year"]] += 1
        totals["works"] += 1
        totals["with_doi"] += bool(doi)
        totals["open_access"] += work["openAccess"] is True
        totals["references"] += len(work["references"])
        for name in ("authors", "venue", "references"):
            totals[f"without_{name}"] += not work[name]
        return True

    # A single ordered scan per file gives a deterministic first-wins policy.
    with output.open("wb") as target, duckdb.connect(config={"threads": 1}) as db:
        with base.open("rb") as source:
            for line in source:
                if not line.endswith(b"\n") or not append(json.loads(line), line):
                    raise ValueError("Invalid or duplicate record in base")
        if (
            not ids
            or original["sha256"] != digest.hexdigest()
            or original["totals"]["works"] != len(ids)
        ):
            raise ValueError("Base export and manifest do not match")
        totals["received"] = len(ids)
        for shard, path in files:
            count = db.execute(
                "SELECT count(*) FROM read_parquet(?)", [str(path)]
            ).fetchone()
            assert count is not None
            stats = Counter(
                received=count[0], filtered=count[0], invalid=0, duplicates=0, added=0
            )
            rows = db.execute(QUERY, [str(path)])
            columns = [c[0] for c in rows.description]
            while batch := rows.fetchmany(512):
                stats["filtered"] -= len(batch)
                for values in batch:
                    row = dict(zip(columns, values, strict=True))
                    work = _work(row)
                    if not work:
                        stats["invalid"] += 1
                    elif not append(work):
                        stats["duplicates"] += 1
                    else:
                        stats["added"] += 1
                        languages[row["language"] or "unknown"] += 1
                        types[row["type"]] += 1
            if not stats["added"] and not allow_empty:
                raise ValueError(f"No usable additions from {shard.name}")
            parts.append(
                {"url": shard.url, "sha256": shard.sha256, "bytes": shard.size, **stats}
            )
            totals.update(stats)
            logging.info("%s: added %d works", shard.name, stats["added"])

    return {
        "schema_version": 1,
        "file": output.name,
        "sample": False,
        "license": "CC0-1.0",
        "source": "https://openalex.org/",
        "base": {
            key: original[key]
            for key in ("file", "sha256", "source", "first_download", "last_download")
        },
        "snapshot": {
            "source": MIRROR,
            "revision": REVISION,
            "shards": parts,
            "languages": languages,
            "types": types,
        },
        "sha256": digest.hexdigest(),
        "totals": totals,
        "fields": fields,
        "years": years,
    }


def find_base(data: Path) -> Path:
    """Locate the original API export before any expensive verification starts."""
    if find_spec("duckdb") is None:
        raise ValueError(
            'Install the backend snapshot extra with pip install -e ".[snapshot]".'
        )
    base = data / "works.jsonl"
    if not base.is_file() or not base.with_suffix(".manifest.json").is_file():
        raise FileNotFoundError(
            "Run ingest_openalex.py first to build works.jsonl and its manifest."
        )
    return base


def publish(
    base: Path, files: list[tuple[Shard, Path]], name: str, allow_empty: bool = False
) -> dict[str, Any]:
    """Merge verified files into one export and replace it with its manifest."""
    data = base.parent
    with TemporaryDirectory(dir=data, suffix=".tmp") as tmp:
        output = Path(tmp) / name
        summary = _write(base, output, files, allow_empty)
        manifest = output.with_suffix(".manifest.json")
        manifest.write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n", "utf-8"
        )
        output.replace(data / output.name)
        manifest.replace(data / manifest.name)
        logging.info("%s: %d works", name, summary["totals"]["works"])
    return summary


def extend(data: Path, cache: Path, download: bool = False) -> None:
    """Append eligible snapshot works while preserving the original API export."""
    base = find_base(data)
    files = [(s, prepare(cache, s, download)) for s in SHARDS]
    publish(base, files, "extended.jsonl")


def main() -> None:
    """Build offline by default and opt in to retrieving the pinned shards."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=CACHE)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--download", action="store_true", help="Download missing pinned files"
    )
    mode.add_argument(
        "--offline", action="store_true", help="Require cached files (default)"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        extend(api.DATA, args.cache_dir, args.download)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
