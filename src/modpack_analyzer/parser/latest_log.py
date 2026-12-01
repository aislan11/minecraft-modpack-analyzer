"""Streaming parser for log4j-style Minecraft logs (``latest.log``, ``debug.log``).

Supported header formats::

    [14:22:01] [main/INFO]: message                                   (vanilla, Fabric)
    [14:22:01] [main/INFO] (FabricLoader/GameProvider) message         (newer Fabric)
    [14:22:01] [main/INFO] [FML]: message                             (Forge 1.12.2)
    [29Nov2026 14:22:01.123] [main/INFO] [cpw.mods.modlauncher/]: msg (Forge/NeoForge 1.13+)
    [14:22:01 INFO]: message                                          (some server forks)

Lines that do not start with a header (stack frames, ``Caused by:``, indented
lists) are attached to the previous record as continuation lines.

The parser works line by line, so arbitrarily large files can be processed
with bounded memory: INFO-level records beyond ``max_info_entries`` are
counted but not retained, and very long continuation blocks are capped.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from modpack_analyzer.models import Document, DocumentKind, LogEntry, ModInfo
from modpack_analyzer.utils.detection import detect_player_names, update_environment_from_line

HEADER_RE = re.compile(
    r"^\[(?P<ts>[^\]]{4,40})\]\s+\[(?P<thread>[^\]]+?)/(?P<level>TRACE|DEBUG|INFO|WARN|WARNING|ERROR|FATAL)\]"
    r"(?:\s+\[(?P<logger>[^\]]+)\])?(?:\s+\((?P<logger2>[^)]+)\))?:?\s?(?P<msg>.*)$"
)
SHORT_HEADER_RE = re.compile(
    r"^\[(?P<ts>\d{1,2}:\d{2}:\d{2})\s+(?P<level>TRACE|DEBUG|INFO|WARN|WARNING|ERROR|FATAL)\]:?\s?(?P<msg>.*)$"
)
_FABRIC_MOD_COUNT = re.compile(r"Loading (\d+) mods:")
_FABRIC_MOD_LINE = re.compile(r"^\t- (?P<id>[a-z0-9_\-.]+) (?P<ver>\S+)\s*$")


@dataclass(slots=True)
class LogParseLimits:
    """Memory limits for very large logs."""

    max_info_entries: int = 20_000
    max_problem_entries: int = 50_000
    max_extra_lines: int = 400


def parse_header(line: str) -> LogEntry | None:
    """Parse a log header line into a :class:`LogEntry` (without line number)."""
    match = HEADER_RE.match(line)
    if match:
        level = match.group("level")
        return LogEntry(
            line_number=0,
            message=match.group("msg"),
            level="WARN" if level == "WARNING" else level,
            timestamp=match.group("ts"),
            thread=match.group("thread"),
            logger=match.group("logger") or match.group("logger2"),
        )
    match = SHORT_HEADER_RE.match(line)
    if match:
        level = match.group("level")
        return LogEntry(
            line_number=0,
            message=match.group("msg"),
            level="WARN" if level == "WARNING" else level,
            timestamp=match.group("ts"),
        )
    return None


def parse_fabric_mod_list(entry: LogEntry, source: str) -> list[ModInfo]:
    """Extract top-level mods from Fabric's ``Loading N mods:`` record."""
    mods: list[ModInfo] = []
    for line in entry.extra_lines:
        match = _FABRIC_MOD_LINE.match(line)
        if match:
            mods.append(ModInfo(mod_id=match.group("id"), version=match.group("ver"), source=source))
    return mods


def parse_log_lines(
    lines: Iterable[str],
    source: str,
    kind: DocumentKind = DocumentKind.LATEST_LOG,
    limits: LogParseLimits | None = None,
) -> Document:
    """Parse an iterable of raw lines into a :class:`Document`.

    Args:
        lines: Raw text lines (with or without trailing newlines).
        source: Display name of the file, used in evidence.
        kind: Document kind to record.
        limits: Retention limits; defaults are suitable for files of any size.
    """
    limits = limits or LogParseLimits()
    doc = Document(path=source, kind=kind)
    counts = {"TRACE": 0, "DEBUG": 0, "INFO": 0, "WARN": 0, "ERROR": 0, "FATAL": 0, "OTHER": 0}
    info_kept = 0
    problem_kept = 0
    current: LogEntry | None = None
    dropped_problems = 0

    def finish(entry: LogEntry | None) -> None:
        if entry is None:
            return
        if entry.level == "INFO" and _FABRIC_MOD_COUNT.search(entry.message):
            count = int(_FABRIC_MOD_COUNT.search(entry.message).group(1))  # type: ignore[union-attr]
            if doc.environment.mod_count is None:
                doc.environment.mod_count = count
                doc.environment.sources["mod_count"] = source
            mods = parse_fabric_mod_list(entry, f"{source} (Fabric mod list)")
            doc.mods.extend(mods)
            # Fabric/Quilt list the running Java as a built-in mod: "- java 17".
            java = next((m.version for m in mods if m.mod_id == "java" and m.version), None)
            if java and doc.environment.java_version is None:
                doc.environment.java_version = java
                doc.environment.sources["java_version"] = source

    line_number = 0
    for raw in lines:
        line_number += 1
        line = raw.rstrip("\r\n")
        entry = parse_header(line)
        if entry is not None:
            finish(current)
            entry.line_number = line_number
            counts[entry.level or "OTHER"] = counts.get(entry.level or "OTHER", 0) + 1
            if "Setting user" in entry.message or "--username" in entry.message:
                doc.player_names |= detect_player_names(entry.message)
            update_environment_from_line(doc.environment, entry.message, source)
            keep = False
            if entry.is_problem:
                if problem_kept < limits.max_problem_entries:
                    keep = True
                    problem_kept += 1
                else:
                    dropped_problems += 1
            elif entry.level == "INFO" and info_kept < limits.max_info_entries:
                keep = True
                info_kept += 1
            if keep:
                doc.entries.append(entry)
            current = entry
            continue
        if current is None:
            # Text before the first header (e.g. a pasted stack trace).
            current = LogEntry(line_number=line_number, message=line)
            counts["OTHER"] += 1
            doc.entries.append(current)
            continue
        if len(current.extra_lines) < limits.max_extra_lines:
            current.extra_lines.append(line)
            if "-Xmx" in line or "--fml." in line or "Java is " in line:
                update_environment_from_line(doc.environment, line, source)
        else:
            current.extra_truncated += 1
    finish(current)

    doc.total_lines = line_number
    doc.level_counts = {k: v for k, v in counts.items() if v}
    if dropped_problems:
        doc.notes.append(
            f"{dropped_problems} warning/error records were counted but not retained (memory limit)."
        )
    if counts["INFO"] > info_kept:
        doc.notes.append(f"{counts['INFO'] - info_kept} INFO records were counted but not retained.")
    return doc
