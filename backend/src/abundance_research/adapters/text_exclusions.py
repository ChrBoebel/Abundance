"""Name damaged texts of frozen corpora that must not be searched.

The bundled list contains no text. It applies only to the exact corpus files
named here. Their data, index and vectors stay unchanged.
"""

from __future__ import annotations

import json
import lzma
import re
from dataclasses import dataclass
from hashlib import sha256
from importlib.resources import files

RESOURCE = "text-exclusions.json.xz"
# SHA-256 of every corpus file that was scanned completely for this list, with
# the number of damaged texts in it. All other listed works are absent there.
CORPORA = {
    # abstracts.jsonl
    "92402ec43578ecde55c4c62fa3079f7e2a381fb3ca2a9786b1c3da750cf3640b": 1,
    # atlas.jsonl
    "30e2ef73b16c41240a75b15563b4cec930fe58c78db88cbca4bbccdac855b8ae": 6,
    # atlas-en-de.jsonl
    "4e3f96c8814b1f6122608274e5f31eb474554aa3309fa242f934847cc1bf7bf5": 6,
    # atlas-en-de-pt-es.jsonl
    "da02a8d0d3f894e1e122b86c82f5fe4c18ff7c8a449bfd36a55d6521203ef8db": 6,
}
REASON = "unicode_noncharacter"
_NONCHARACTER = re.compile(
    "[\ufdd0-\ufdef" + "".join(chr(plane << 16 | 0xFFFE) + chr(plane << 16 | 0xFFFF) for plane in range(17)) + "]"
)


class ExclusionError(ValueError):
    """A problem with the list. The message names no document and no text."""


@dataclass(frozen=True, slots=True)
class TextExclusions:
    """Map document IDs to the digest of the exact text that was reviewed."""

    version: str
    digests: dict[str, str]
    expected: int

    def confirm_count(self, found: int) -> None:
        """Notice a missing entry instead of searching a damaged text."""
        if found != self.expected:
            raise ExclusionError("text exclusions do not cover this corpus")

    def confirm(self, document_id: str, text: str) -> None:
        """Reject an entry that was written for another or an intact text."""
        if sha256(text.encode()).hexdigest() != self.digests[document_id]:
            raise ExclusionError("text exclusions name a different text")
        if not _NONCHARACTER.search(text):
            raise ExclusionError("text exclusions name an intact text")


def _read_resource() -> bytes:
    packed = files("abundance_research") / "resources" / RESOURCE
    return lzma.decompress(packed.read_bytes())


def _parse(content: bytes) -> dict[str, str]:
    rows = json.loads(content.decode("utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError
    digests: dict[str, str] = {}
    for row in rows:
        if (
            not isinstance(row, dict)
            or row.keys() != {"id", "sha256", "reason"}
            or not all(isinstance(value, str) for value in row.values())
            or not row["id"].strip()
            or row["id"] in digests
            or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"])
            or row["reason"] != REASON
        ):
            raise ValueError
        digests[row["id"]] = row["sha256"]
    return digests


def load_exclusions(corpus_sha256: str) -> TextExclusions | None:
    """Return the list for a frozen corpus, or None for every other corpus."""
    if corpus_sha256 not in CORPORA:
        return None
    try:
        content = _read_resource()
        digests = _parse(content)
    except (OSError, EOFError, lzma.LZMAError, ValueError, RecursionError) as exc:
        raise ExclusionError("text exclusions are missing or invalid") from exc
    parts = json.dumps([corpus_sha256, sha256(content).hexdigest()])
    version = f"v1-{sha256(parts.encode()).hexdigest()[:16]}"
    return TextExclusions(version, digests, CORPORA[corpus_sha256])
