"""Input parsers and safe file reading.

:func:`parse_document` is the single entry point used by the analyzer: it
detects the file type and dispatches to the matching parser.
"""

from __future__ import annotations

import gzip
import io
import re
from collections.abc import Iterator
from pathlib import Path

from modpack_analyzer.models import Document, DocumentKind, LogEntry
from modpack_analyzer.parser.crash_report import parse_crash_report_lines
from modpack_analyzer.parser.latest_log import LogParseLimits, parse_log_lines
from modpack_analyzer.utils.detection import (
    detect_document_kind,
    detect_player_names,
    parse_memory_flag,
)

DEFAULT_MAX_BYTES = 256 * 1024 * 1024
HEAD_BYTES = 16 * 1024
MAX_JVM_LINES = 5_000

__all__ = ["DEFAULT_MAX_BYTES", "parse_document", "read_head"]


def _is_gzip(path: Path) -> bool:
    return path.suffix.lower() == ".gz"


def read_head(path: Path, size: int = HEAD_BYTES) -> bytes:
    """First ``size`` bytes of the (decompressed) file."""
    if _is_gzip(path):
        with gzip.open(path, "rb") as handle:
            return handle.read(size)
    with path.open("rb") as handle:
        return handle.read(size)


def looks_binary(head: bytes) -> bool:
    """Heuristic: NUL bytes in the first block mean this is not a text log."""
    return b"\x00" in head[:8192]


def iter_lines(path: Path, max_bytes: int) -> tuple[Iterator[str], bool]:
    """Yield text lines, reading at most ``max_bytes``.

    For plain files larger than ``max_bytes`` only the *end* of the file is
    read, because crashes are almost always logged last. Gzip files are read
    from the start and cut off after ``max_bytes`` of decompressed text.

    Returns:
        A line iterator and whether the file was truncated.
    """
    if _is_gzip(path):
        def gz_lines() -> Iterator[str]:
            read = 0
            with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="") as handle:
                for line in handle:
                    read += len(line)
                    if read > max_bytes:
                        return
                    yield line

        return gz_lines(), False

    size = path.stat().st_size
    truncated = size > max_bytes

    def plain_lines() -> Iterator[str]:
        with path.open("rb") as raw:
            if truncated:
                raw.seek(size - max_bytes)
                raw.readline()  # drop the partial first line
            text = io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline="")
            yield from text

    return plain_lines(), truncated


_JRE_VERSION = re.compile(r"JRE version:.*?\((?P<v>[\d._+\-a-z]+)\)")
_PROBLEM_FRAME = re.compile(r"^#\s+(?:[CJjVv]\s+\[|Problematic frame)")


def parse_jvm_crash_lines(lines: Iterator[str], source: str) -> Document:
    """Parse a JVM fatal error log (``hs_err_pid*.log``).

    The whole relevant header is exposed as one ``FATAL`` entry so rules can
    search it for driver library names or native memory failures.
    """
    doc = Document(path=source, kind=DocumentKind.JVM_CRASH)
    kept: list[str] = []
    total = 0
    for raw in lines:
        total += 1
        line = raw.rstrip("\r\n")
        if len(kept) < MAX_JVM_LINES:
            kept.append(line)
        if "JRE version:" in line and doc.environment.java_version is None:
            match = _JRE_VERSION.search(line)
            if match:
                doc.environment.java_version = match.group("v")
                doc.environment.sources["java_version"] = source
        if line.startswith(("jvm_args:", "java_command:")):
            memory = parse_memory_flag(line)
            if memory and doc.environment.allocated_memory_mb is None:
                doc.environment.allocated_memory_mb = memory
                doc.environment.sources["allocated_memory_mb"] = source
            doc.player_names |= detect_player_names(line)
    doc.total_lines = total
    if total > MAX_JVM_LINES:
        doc.truncated = True
        doc.notes.append(f"Only the first {MAX_JVM_LINES} lines of the JVM crash log were inspected.")
    headline = next((l for l in kept if l.startswith("#  ") and l.strip("# ")), "JVM fatal error")
    doc.entries.append(LogEntry(line_number=1, message=headline.strip("# "), level="FATAL", extra_lines=kept))
    doc.level_counts = {"FATAL": 1}
    return doc


def parse_document(
    path: Path,
    display_name: str,
    max_bytes: int = DEFAULT_MAX_BYTES,
    limits: LogParseLimits | None = None,
) -> Document | None:
    """Detect the type of ``path`` and parse it.

    Returns ``None`` for files that are clearly not text (binary data).
    Raises ``OSError`` if the file cannot be read.
    """
    head_bytes = read_head(path)
    if looks_binary(head_bytes):
        return None
    head = head_bytes.decode("utf-8", errors="replace")
    kind = detect_document_kind(path.name, head)
    lines, truncated = iter_lines(path, max_bytes)
    if kind is DocumentKind.CRASH_REPORT:
        doc = parse_crash_report_lines(lines, display_name)
    elif kind is DocumentKind.JVM_CRASH:
        doc = parse_jvm_crash_lines(lines, display_name)
    else:
        doc = parse_log_lines(lines, display_name, kind=kind, limits=limits)
        if kind is DocumentKind.UNKNOWN:
            doc.notes.append("Unrecognised format; lines were scanned as plain text.")
    if truncated:
        doc.truncated = True
        doc.notes.insert(
            0,
            f"File larger than {max_bytes // (1024 * 1024)} MiB: only the last part was analysed.",
        )
    return doc
