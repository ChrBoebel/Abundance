"""Build the local scholarly search corpus from CC0 OpenAlex metadata."""

import argparse
import gzip
import hashlib
import html
import json
import logging
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import IncompleteRead
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

DATA = Path(__file__).resolve().parents[1] / "data"
FIELDS = range(11, 37)
PERIODS = ("1800-2019", "2020-2023", "2024-2026")
PAGES = (17, 7, 9)
PAGE_SIZE = 200
SELECT = "id,title,authorships,publication_year,primary_location,doi,cited_by_count,primary_topic,referenced_works,open_access"


def page_url(field, period, page, *, has_doi=True):
    """Build the public works query for one field and publication period."""
    if field is None:
        subset = "type:conference-paper"
    else:
        subset = f"primary_topic.field.id:{field},has_doi:{str(has_doi).lower()}"
    types = "" if field is None else ",type:article|book|review|preprint"
    params = {
        "filter": f"{subset},is_retracted:false{types},publication_year:{period}",
        "sort": "cited_by_count:desc",
        "select": SELECT,
        "per_page": PAGE_SIZE,
        "page": page,
    }
    return "https://api.openalex.org/works?" + urlencode(params)


def clean(value):
    """Remove title markup and normalize whitespace."""
    plain = re.sub(r"</?[A-Za-z][^<>]*>", "", value or "")
    return " ".join(html.unescape(plain).split())


def work_id(url):
    """Extract canonical OpenAlex work IDs."""
    value = (url or "").rsplit("/", 1)[-1]
    return value if re.fullmatch(r"W[0-9]+", value) else ""


def normalize(row):
    """Reduce a work to the searchable metadata and citation graph."""
    topic = row.get("primary_topic") or {}
    field = (topic.get("field") or {}).get("display_name")
    subfield = (topic.get("subfield") or {}).get("display_name")
    source = (row.get("primary_location") or {}).get("source") or {}
    title = clean(row.get("title"))
    key = work_id(row.get("id"))
    year = row.get("publication_year")
    doi = (row.get("doi") or "").removeprefix("https://doi.org/").strip().lower()
    if not (title and key and field and isinstance(year, int) and 1800 <= year <= 2026):
        return None
    if doi and not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        return None
    authors = [
        clean((a.get("author") or {}).get("display_name"))
        for a in row.get("authorships") or []
    ]
    refs = [work_id(r) for r in row.get("referenced_works") or []]
    return {
        "id": key,
        "title": title,
        "authors": [a for a in authors if a],
        "year": year,
        "venue": clean(source.get("display_name")),
        "doi": doi,
        "url": "https://doi.org/" + quote(doi, safe="/:;()")
        if doi
        else f"https://openalex.org/{key}",
        "citations": row.get("cited_by_count"),
        "field": field,
        "references": list(dict.fromkeys(r for r in refs if r and r != key)),
        "openAccess": (row.get("open_access") or {}).get("is_oa"),
        "source": "OpenAlex",
        "keywords": [k for k in (topic.get("display_name"), subfield) if k],
    }


class Downloader:
    """Throttle all workers together and stop on permanent errors."""

    def __init__(self):
        """Share pacing and cancellation across concurrent page requests."""
        self.lock = threading.Lock()
        self.next_request = 0.0
        self.stopped = threading.Event()

    def fetch(self, url):
        """Fetch public metadata at up to four requests per second."""
        req = Request(
            url,
            headers={"Accept-Encoding": "gzip", "User-Agent": "AbundanceResearch/1.0"},
        )
        for attempt in range(5):
            with self.lock:
                if self.stopped.wait(max(0, self.next_request - time.monotonic())):
                    raise RuntimeError("Download cancelled")
                self.next_request = time.monotonic() + 0.25
            delay = 2 ** (attempt + 1)
            try:
                with urlopen(req, timeout=40) as response:
                    body = response.read()
                    if response.headers.get("Content-Encoding") == "gzip":
                        body = gzip.decompress(body)
                    return json.loads(body)["results"]
            except HTTPError as exc:
                if exc.code not in (429, 500, 502, 503, 504) or attempt == 4:
                    raise
                retry = exc.headers.get("Retry-After", "")
                if retry.isdigit():
                    delay = max(delay, int(retry))
                if delay > 90:
                    raise
                with self.lock:
                    self.next_request = max(self.next_request, time.monotonic() + delay)
            except (
                URLError,
                TimeoutError,
                IncompleteRead,
                ConnectionError,
                EOFError,
                json.JSONDecodeError,
            ):
                if attempt == 4:
                    raise
            logging.warning("Retrying in %ds: %s", delay, url)
            self.stopped.wait(delay)

    def download(self, task):
        """Cache a normalized page atomically for resuming interrupted builds."""
        path, url = task
        if path.exists():
            return
        try:
            rows = self.fetch(url)
            works = [w for row in rows if (w := normalize(row))]
            if not works:
                raise ValueError(f"No usable records: {url}")
            page = {
                "url": url,
                "downloaded": datetime.now(timezone.utc).isoformat(),
                "received": len(rows),
                "works": works,
            }
            with TemporaryDirectory(dir=path.parent) as tmp:
                temp = Path(tmp) / path.name
                temp.write_text(json.dumps(page, ensure_ascii=False), encoding="utf-8")
                temp.replace(path)
        except Exception:
            self.stopped.set()
            raise


def tasks(cache, counts):
    """Round-robin through disciplines before fetching deeper pages."""
    for page in range(1, max(counts) + 1):
        for period, limit in zip(PERIODS, counts, strict=True):
            if page <= limit:
                for field in FIELDS:
                    yield (
                        cache / f"{field}-{period}-{page}.json",
                        page_url(field, period, page),
                    )


def supplements(cache, conference_pages):
    """Include conference papers across disciplines and highly cited works without a DOI."""
    for period in PERIODS:
        for page in range(1, conference_pages + 1):
            yield (
                cache / f"conference-{period}-{page}.json",
                page_url(None, period, page),
            )
        for field in FIELDS:
            yield (
                cache / f"nodoi-{field}-{period}.json",
                page_url(field, period, 1, has_doi=False),
            )


def sample_limit(path):
    """Select a small cross-section from the first page of each query."""
    if path.name.startswith("nodoi-"):
        return 2
    if not path.name.endswith("-1.json"):
        return 0
    return 24 if path.name.startswith("conference-") else 10


def _validate_work(work, path):
    """Reject damaged page entries before replacing the searchable collection."""
    citations = work["citations"]
    references = work["references"]
    if not (
        work_id(work["id"]) == work["id"]
        and work["id"]
        and work["source"] == "OpenAlex"
        and isinstance(work["title"], str)
        and work["title"]
        and isinstance(work["field"], str)
        and work["field"]
        and isinstance(work["year"], int)
        and 1800 <= work["year"] <= 2026
        and isinstance(work["venue"], str)
        and isinstance(work["doi"], str)
        and work["url"].startswith(("https://doi.org/", "https://openalex.org/"))
        and (citations is None or (type(citations) is int and citations >= 0))
        and (work["openAccess"] is None or isinstance(work["openAccess"], bool))
        and all(
            isinstance(work[key], list) and all(isinstance(v, str) for v in work[key])
            for key in ("keywords", "authors", "references")
        )
        and len(references) == len(set(references))
        and work["id"] not in references
    ):
        raise ValueError(f"Invalid normalized work in {path}")


def publish(pages, output, *, sample=False):
    """Stream cached pages into a deduplicated JSONL file and its audit manifest."""
    with TemporaryDirectory(dir=output.parent, suffix=".tmp") as tmp:
        temp = Path(tmp) / output.name
        summary = _write_corpus(pages, temp, sample)
        manifest = output.with_suffix(".manifest.json")
        manifest_temp = Path(tmp) / manifest.name
        manifest_temp.write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        temp.replace(output)
        manifest_temp.replace(manifest)
        logging.info(
            "Exported %d works in %d fields to %s",
            summary["totals"]["works"],
            len(summary["fields"]),
            output,
        )


def _write_corpus(pages, output, sample):
    ids = set()
    dois = set()
    fields: Counter[str] = Counter()
    years: Counter[int] = Counter()
    totals: Counter[str] = Counter(duplicates=0)
    digest = hashlib.sha256()
    queries = []
    downloads = []
    with output.open("wb") as stream:
        for path, url in pages:
            limit = sample_limit(path) if sample else None
            if limit == 0:
                continue
            page = json.loads(path.read_text(encoding="utf-8"))
            works = page["works"]
            if (
                page["url"] != url
                or not works
                or not len(works) <= page["received"] <= PAGE_SIZE
            ):
                raise ValueError(f"Inconsistent cache entry: {path}")
            queries.append(path.name)
            downloads.append(page["downloaded"])
            totals["received"] += page["received"]
            totals["invalid"] += page["received"] - len(works)
            accepted = 0
            for index, work in enumerate(works):
                if limit is not None and accepted >= limit:
                    totals["outside_sample"] += len(works) - index
                    break
                _validate_work(work, path)
                key, doi = work["id"], work["doi"]
                if key in ids or (doi and doi in dois):
                    totals["duplicates"] += 1
                    continue
                ids.add(key)
                if doi:
                    dois.add(doi)
                fields[work["field"]] += 1
                years[work["year"]] += 1
                totals["without_authors"] += not work["authors"]
                totals["without_venue"] += not work["venue"]
                totals["without_references"] += not work["references"]
                totals["references"] += len(work["references"])
                totals["open_access"] += work["openAccess"] is True
                line = (
                    json.dumps(work, ensure_ascii=False, separators=(",", ":")) + "\n"
                )
                encoded = line.encode("utf-8")
                stream.write(encoded)
                digest.update(encoded)
                accepted += 1

    if not ids:
        raise ValueError("No works to export")
    totals["works"] = len(ids)
    totals["with_doi"] = len(dois)
    return {
        "source": "https://api.openalex.org/works",
        "license": "CC0-1.0",
        "schema_version": 1,
        "sample": sample,
        "file": output.name,
        "sha256": digest.hexdigest(),
        "first_download": min(downloads),
        "last_download": max(downloads),
        "totals": totals,
        "fields": fields,
        "years": years,
        "pages": queries,
    }


def main():
    """Download missing pages and publish only after all pages are available."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=DATA / ".openalex")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Require all requested pages to be cached",
    )
    parser.add_argument(
        "--write-sample", action="store_true", help="Also replace the versioned sample"
    )
    parser.add_argument(
        "--pages",
        type=int,
        nargs=3,
        default=PAGES,
        metavar=PERIODS,
        help="DOI pages per field in each period",
    )
    parser.add_argument(
        "--conference-pages", type=int, default=8, help="Conference pages per period"
    )
    args = parser.parse_args()
    if any(n < 1 or n > 50 for n in [*args.pages, args.conference_pages]):
        parser.error("Use 1 to 50 pages per query (200 results per page)")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cache = args.cache_dir
    pages = [*tasks(cache, args.pages), *supplements(cache, args.conference_pages)]
    missing = [task for task in pages if not task[0].exists()]
    if missing and args.offline:
        parser.error(f"{len(missing)} pages missing from {cache}")
    if missing:
        cache.mkdir(parents=True, exist_ok=True)
        logging.info("Downloading %d missing pages to %s", len(missing), cache)
        downloader = Downloader()
        with ThreadPoolExecutor(max_workers=6) as pool:
            try:
                for n, _ in enumerate(pool.map(downloader.download, missing), start=1):
                    if n % 50 == 0:
                        logging.info("Downloaded %d of %d pages", n, len(missing))
            finally:
                downloader.stopped.set()
    publish(pages, DATA / "works.jsonl")
    if args.write_sample:
        publish(pages, DATA / "sample.jsonl", sample=True)


if __name__ == "__main__":
    main()
