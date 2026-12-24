"""Look up retractions, corrections and concerns by exact DOI in a bundled, pinned list.

The search indexes stay as they were built. This list lies beside them and has its
own version. No entry only means that no notice is known here.
"""

from __future__ import annotations

import json
import logging
import lzma
import re
from collections.abc import Mapping
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
from urllib.parse import unquote

from abundance_research.application.works import (
    page_dois,
    publication_id,
    weightiest,
)
from abundance_research.domain import (
    NoticeCheck,
    NoticeSource,
    PublicationNotice,
    PublicationStatus,
)
from abundance_research.observability import ArtifactKind, ArtifactRevision

logger = logging.getLogger(__name__)

RESOURCE = "publication-notices.txt.xz"
# Hash of the unpacked text. `scripts/build_notices.py` prints it for a new release.
CONTENT_SHA256 = "cc0f4f63b9df03d395b84e0216da8ee87cac2ce813470fbb64a5393fa508ff0d"
SCHEMA = 1
CODES = {
    "r": PublicationStatus.RETRACTED,
    "e": PublicationStatus.EXPRESSION_OF_CONCERN,
    "c": PublicationStatus.CORRECTED,
    "i": PublicationStatus.REINSTATED,
    "u": PublicationStatus.UNCLEAR,
}
# Doubts named by `scripts/audit_notices.py`, kept with every entry.
DOUBTS = {
    "correction_after_expression_of_concern": "c",
    "doi_also_used_for_another_notice": "n",
    "doi_shared_by_several_papers": "p",
    "other_notice_after_retraction": "o",
    "retraction_and_reinstatement_on_one_day": "d",
    "undated_notice": "u",
}
_DOI_LINK = re.compile(r"https?://(?:dx\.|www\.)?doi\.org/", re.IGNORECASE)


def _names(value: str) -> list[str]:
    """Return the spellings under which the list can hold a DOI, link or work key."""
    text = value.strip()
    if text.startswith("arxiv:"):
        return ["10.48550/arxiv." + text.removeprefix("arxiv:").lower()]
    if link := _DOI_LINK.match(text):
        # Cut before decoding. An encoded "?" or "#" is part of the name.
        path = re.split(r"[?#]", text[link.end() :], maxsplit=1)[0]
        # The list also holds a few names with literal percent signs.
        return [unquote(path).lower(), path.lower()]
    if text.lower().startswith("doi:"):
        text = text[4:].lstrip()
    if "://" not in text:
        return [text.lower()]
    key = publication_id(text)
    return [*(_names(key) if key else []), *page_dois(text)]


class PublicationNotices:
    """Hold one release of the list, or say that there is none."""

    name = "publication-notices"

    def __init__(self, entries: Mapping[str, str], *, as_of: str = "", version: str = "") -> None:
        """Keep raw entries by DOI. Without a version, nothing was checked."""
        self._entries = entries
        self.check = NoticeCheck(available=bool(version), as_of=as_of or None)
        self.version = version or "unavailable"

    @property
    def size(self) -> int:
        """Return the number of works with a notice.

        There is no `__len__`, because an unavailable list must not pass for no list.
        """
        return len(self._entries)

    @classmethod
    def parse(cls, packed: bytes, *, expected: str) -> PublicationNotices:
        """Read a release and fail unless it is exactly the expected one."""
        content = lzma.decompress(packed)
        digest = sha256(content).hexdigest()
        if digest != expected:
            raise ValueError("The notice list does not match its pinned hash")
        first, *lines = content.decode("ascii").splitlines()
        header = json.loads(first)
        if header["schema"] != SCHEMA or header["works"] != len(lines):
            raise ValueError("The notice list has an unknown format")
        entries = dict(line.split("\t", 1) for line in lines)
        return cls(entries, as_of=header["as_of"], version=f"{header['as_of']}+{digest[:12]}")

    def find(self, *identifiers: str | None) -> PublicationNotice | None:
        """Return the weightiest notice under any of these DOIs, links or work keys."""
        found = [
            _notice(doi, entry)
            for value in identifiers
            if value
            for doi in _names(value)
            if (entry := self._entries.get(doi))
        ]
        return weightiest(found)

    def observability_artifacts(self, model_alias: str) -> tuple[ArtifactRevision, ...]:
        """Name the release, so that runs with different lists can be told apart."""
        return (ArtifactRevision(kind=ArtifactKind.DATASET, name=self.name, version=self.version),)


def _notice(doi: str, entry: str) -> PublicationNotice:
    code, date, notice, doubts = entry.split("\t")
    status = CODES[code]
    # A later retraction settles what a correction of an earlier concern left open.
    settled = DOUBTS["correction_after_expression_of_concern"]
    open_doubts = doubts.replace(settled, "") if status is PublicationStatus.RETRACTED else doubts
    # These two would end the path of the link.
    target = (doi if notice == "=" else notice).replace("#", "%23").replace("?", "%3F")
    return PublicationNotice(
        status=status,
        source=NoticeSource.REGISTRY,
        date=date or None,
        url=f"https://doi.org/{target}" if target else None,
        uncertain=bool(open_doubts),
    )


@lru_cache(maxsize=1)
def bundled_notices() -> PublicationNotices:
    """Load the list shipped with this package once per process.

    A missing or changed file must not stop search. It is logged, and every answer
    and report then says that the status was not checked.
    """
    try:
        packed = (files("abundance_research") / "resources" / RESOURCE).read_bytes()
        return PublicationNotices.parse(packed, expected=CONTENT_SHA256)
    except (OSError, EOFError, lzma.LZMAError, ValueError, KeyError) as exc:
        logger.warning(
            "Publication notices are unavailable (%s). Retractions are not checked.",
            type(exc).__name__,
        )
        return PublicationNotices({})
