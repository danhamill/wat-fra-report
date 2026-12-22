"""Lossless source documents for parsed HEC-WAT files."""

from __future__ import annotations

import codecs
import os
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
from typing import Generic, TypeVar


T = TypeVar("T")
_XML_ENCODING_PATTERN = re.compile(
    br"<\?xml\s+[^>]*encoding\s*=\s*['\"]([^'\"]+)['\"]",
    re.IGNORECASE,
)


class SourceDecodeError(ValueError):
    """Raised when source bytes cannot be decoded for semantic parsing."""


@dataclass(frozen=True)
class SourceSnapshot:
    size: int
    modified_ns: int
    sha256: str


@dataclass(frozen=True)
class SourceDocument:
    """Original source bytes and their decoded analysis view."""

    path: Path
    content: bytes
    encoding: str
    text: str
    sha256: str
    modified_ns: int

    @property
    def snapshot(self) -> SourceSnapshot:
        return SourceSnapshot(len(self.content), self.modified_ns, self.sha256)

    def serialize(self) -> bytes:
        """Return the exact original byte sequence."""
        return self.content


@dataclass(frozen=True)
class ParsedDocument(Generic[T]):
    """A normalized parsed value paired with its lossless source."""

    source: SourceDocument
    value: T

    def serialize(self) -> bytes:
        """Return the exact original source bytes."""
        return self.source.serialize()


def _declared_xml_encoding(content: bytes) -> str | None:
    match = _XML_ENCODING_PATTERN.search(content[:512])
    if match is None:
        return None
    try:
        return match.group(1).decode("ascii")
    except UnicodeDecodeError as error:
        raise SourceDecodeError("XML encoding declaration is not ASCII") from error


def _decode(content: bytes, xml: bool) -> tuple[str, str]:
    candidates: list[str] = []
    if content.startswith(codecs.BOM_UTF8):
        candidates.append("utf-8-sig")
    elif content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        candidates.append("utf-16")
    elif xml and (declared := _declared_xml_encoding(content)) is not None:
        candidates.append(declared)
    else:
        candidates.extend(("utf-8", "windows-1252"))

    last_error: LookupError | UnicodeDecodeError | None = None
    for encoding in candidates:
        try:
            canonical = codecs.lookup(encoding).name
            return canonical, content.decode(encoding, errors="strict")
        except (LookupError, UnicodeDecodeError) as error:
            last_error = error
    attempted = ", ".join(repr(item) for item in candidates)
    raise SourceDecodeError(f"Cannot decode source using {attempted}") from last_error


def read_source_document(path: Path, *, xml: bool = False) -> SourceDocument:
    """Read a source file without changing or normalizing its bytes."""
    source = path.resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Source file not found: {source}")
    with source.open("rb") as stream:
        content = stream.read()
        modified_ns = os.fstat(stream.fileno()).st_mtime_ns
    encoding, text = _decode(content, xml)
    return SourceDocument(
        path=source,
        content=content,
        encoding=encoding,
        text=text,
        sha256=sha256(content).hexdigest(),
        modified_ns=modified_ns,
    )
