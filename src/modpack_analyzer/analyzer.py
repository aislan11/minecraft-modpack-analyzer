"""High-level analysis pipeline: discover inputs, parse, diagnose, redact.

Example::

    from modpack_analyzer.analyzer import AnalysisOptions, analyze_path

    result = analyze_path(Path(".minecraft"), AnalysisOptions(redact=True))
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, UTC
from pathlib import Path

from modpack_analyzer import __version__
from modpack_analyzer.engine.diagnostic_engine import (
    AnalysisContext,
    DiagnosticEngine,
    find_root_causes,
    group_errors,
)
from modpack_analyzer.models import AnalysisResult, Document, DocumentKind, Environment, ModInfo
from modpack_analyzer.parser import DEFAULT_MAX_BYTES, parse_document
from modpack_analyzer.parser.mod_list import scan_mods_folder
from modpack_analyzer.utils.privacy import Redactor
from modpack_analyzer.utils.stacktrace import find_suspects

ProgressCallback = Callable[[str], None]

_INSTANCE_SUBDIRS = (".minecraft", "minecraft")
_TEXT_SUFFIXES = (".log", ".txt", ".log.gz")
MAX_LOOSE_FILES = 20


class InputError(Exception):
    """Raised when the given path cannot be analysed (missing, empty, unreadable)."""


@dataclass(slots=True)
class AnalysisOptions:
    """Options controlling discovery and output."""

    redact: bool = True
    max_bytes: int = DEFAULT_MAX_BYTES
    max_crash_reports: int | None = 3
    """Newest crash reports to read from a ``crash-reports`` folder (``None`` = all)."""
    scan_mods: bool = True
    """Read metadata from jars in a ``mods`` folder when one is found."""


@dataclass(slots=True)
class DiscoveredInputs:
    """Files found for analysis."""

    root: Path
    files: list[Path] = field(default_factory=list)
    mods_dir: Path | None = None
    notes: list[str] = field(default_factory=list)


def _newest(paths: list[Path], count: int | None) -> list[Path]:
    ordered = sorted(paths, key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    return ordered if count is None else ordered[:count]


def _instance_root(directory: Path) -> Path:
    """Return the folder that actually contains ``logs``/``mods`` for launcher instance folders."""
    if any((directory / name).is_dir() for name in ("logs", "crash-reports", "mods")):
        return directory
    for sub in _INSTANCE_SUBDIRS:
        candidate = directory / sub
        if candidate.is_dir() and any((candidate / n).is_dir() for n in ("logs", "crash-reports", "mods")):
            return candidate
    return directory


def discover_inputs(path: Path, options: AnalysisOptions) -> DiscoveredInputs:
    """Find the files to analyse for a file or directory argument.

    For a game or instance directory MCA reads ``logs/latest.log`` (or
    ``logs/debug.log`` if there is no latest.log), the newest crash reports,
    the newest JVM ``hs_err_pid*.log`` files and the ``mods`` folder.
    """
    if not path.exists():
        raise InputError(f"Path not found: {path}")
    if path.is_file():
        return DiscoveredInputs(root=path.parent, files=[path])
    if not path.is_dir():
        raise InputError(f"Not a file or directory: {path}")

    root = _instance_root(path)
    found = DiscoveredInputs(root=root)
    name = root.name.lower()

    if name == "mods":
        found.mods_dir = root
        found.notes.append("Only a mods folder was given: no logs to analyse, jar metadata only.")
        return found
    if name == "crash-reports":
        reports = [p for p in root.glob("*.txt") if p.is_file()]
        found.files = _newest(reports, options.max_crash_reports)
        if options.max_crash_reports is not None and len(reports) > options.max_crash_reports:
            found.notes.append(
                f"{len(reports)} crash reports found; analysed the newest {options.max_crash_reports} "
                "(use --all-crash-reports to include every one)."
            )
        return found
    if name == "logs":
        latest = root / "latest.log"
        if latest.is_file():
            found.files.append(latest)
        elif (root / "debug.log").is_file():
            found.files.append(root / "debug.log")
        return found

    logs = root / "logs"
    if (logs / "latest.log").is_file():
        found.files.append(logs / "latest.log")
    elif (logs / "debug.log").is_file():
        found.files.append(logs / "debug.log")
        found.notes.append("No latest.log found; using debug.log instead.")
    crash_dir = root / "crash-reports"
    if crash_dir.is_dir():
        reports = [p for p in crash_dir.glob("*.txt") if p.is_file()]
        found.files.extend(_newest(reports, options.max_crash_reports))
        if options.max_crash_reports is not None and len(reports) > options.max_crash_reports:
            found.notes.append(
                f"{len(reports)} crash reports found; analysed the newest {options.max_crash_reports}."
            )
    found.files.extend(_newest([p for p in root.glob("hs_err_pid*.log") if p.is_file()], 2))
    if (root / "mods").is_dir():
        found.mods_dir = root / "mods"

    if not logs.is_dir() and not crash_dir.is_dir():
        # A plain folder of files (e.g. logs a player sent you): read the text files in it.
        loose = [
            p for p in sorted(root.iterdir()) if p.is_file() and p.name.lower().endswith(_TEXT_SUFFIXES)
        ]
        found.files = loose[:MAX_LOOSE_FILES]
        if len(loose) > MAX_LOOSE_FILES:
            found.notes.append(f"Only the first {MAX_LOOSE_FILES} text files in the folder were read.")
    return found


def _display_name(file: Path, root: Path) -> str:
    try:
        return file.relative_to(root).as_posix()
    except ValueError:
        return file.name


def _merge_environment(documents: list[Document]) -> Environment:
    priority = {DocumentKind.CRASH_REPORT: 0, DocumentKind.LATEST_LOG: 1, DocumentKind.DEBUG_LOG: 2}
    env = Environment()
    for doc in sorted(documents, key=lambda d: priority.get(d.kind, 3)):
        env.merge(doc.environment, doc.path)
    return env


def _merge_mods(documents: list[Document]) -> list[ModInfo]:
    seen: set[tuple[str, str | None]] = set()
    mods: list[ModInfo] = []
    ordered = sorted(documents, key=lambda d: 0 if d.kind is DocumentKind.CRASH_REPORT else 1)
    for doc in ordered:
        for mod in doc.mods:
            key = (mod.mod_id, mod.version)
            if key in seen:
                continue
            seen.add(key)
            mods.append(mod)
    return mods


def _crash_report_age_notes(documents: list[Document], files: dict[str, Path]) -> list[str]:
    notes: list[str] = []
    latest = next((d for d in documents if d.kind is DocumentKind.LATEST_LOG), None)
    if latest is None or latest.path not in files:
        return notes
    latest_time = files[latest.path].stat().st_mtime
    for doc in documents:
        if doc.kind is DocumentKind.CRASH_REPORT and doc.path in files:
            age_hours = (latest_time - files[doc.path].stat().st_mtime) / 3600
            if age_hours > 1:
                notes.append(
                    f"{doc.path} is about {age_hours:.0f} hour(s) older than latest.log; it may describe an "
                    "earlier crash than the last session."
                )
    return notes


def analyze_path(
    path: Path | str,
    options: AnalysisOptions | None = None,
    progress: ProgressCallback | None = None,
) -> AnalysisResult:
    """Analyse a log file, crash report, or game/instance directory.

    Args:
        path: File or directory to analyse.
        options: Discovery and privacy options.
        progress: Optional callback receiving short human-readable status messages.

    Raises:
        InputError: If the path does not exist or contains nothing to analyse.
    """
    options = options or AnalysisOptions()
    path = Path(path)
    report = progress or (lambda _message: None)

    inputs = discover_inputs(path, options)
    notes = list(inputs.notes)
    documents: list[Document] = []
    file_by_name: dict[str, Path] = {}
    for file in inputs.files:
        display = _display_name(file, inputs.root)
        report(f"Reading {display}")
        try:
            doc = parse_document(file, display, max_bytes=options.max_bytes)
        except OSError as exc:
            notes.append(f"Could not read {display}: {exc.strerror or exc}")
            continue
        if doc is None:
            notes.append(f"Skipped {display}: it does not look like a text log.")
            continue
        documents.append(doc)
        file_by_name[display] = file

    jar_mods: list[ModInfo] = []
    if inputs.mods_dir is not None and options.scan_mods:
        report("Reading mod metadata from the mods folder")
        scan = scan_mods_folder(inputs.mods_dir)
        jar_mods = scan.mods
        notes.extend(scan.notes)
        if scan.unreadable:
            notes.append(f"{len(scan.unreadable)} jar(s) could not be opened: {', '.join(scan.unreadable[:10])}")
        if scan.without_metadata:
            notes.append(f"{len(scan.without_metadata)} jar(s) have no recognised mod metadata (libraries or unsupported formats).")
        if scan.disabled:
            notes.append(f"{len(scan.disabled)} disabled mod file(s) were ignored.")

    if not documents and not jar_mods:
        raise InputError(f"Nothing to analyse in {path}: no logs, crash reports or mod jars were found.")

    environment = _merge_environment(documents)
    if jar_mods and environment.mod_count is None:
        environment.mod_count = len(jar_mods)
        environment.sources["mod_count"] = "mods folder"
    mods = _merge_mods(documents)

    ctx = AnalysisContext(
        documents=documents,
        environment=environment,
        mods=mods,
        jar_mods=jar_mods,
        mods_folder_scanned=bool(inputs.mods_dir and options.scan_mods),
    )
    report("Running diagnostic rules")
    diagnoses, engine_notes = DiagnosticEngine().run(ctx)
    notes.extend(engine_notes)
    for doc in documents:
        notes.extend(f"{doc.path}: {n}" for n in doc.notes)
    notes.extend(_crash_report_age_notes(documents, file_by_name))

    references: Counter[tuple[str, str]] = Counter()
    for found in ctx.exceptions():
        if found.entry.level not in ("ERROR", "FATAL"):
            continue
        for suspect in find_suspects(found.exception.frames, ctx.jar_to_mod, ctx.mixin_to_mod):
            references[(suspect.mod_id or suspect.key, suspect.kind)] += suspect.count

    counts = Counter[str]()
    for doc in documents:
        for level, value in doc.level_counts.items():
            counts[level] += value
        counts["lines"] += doc.total_lines
    result = AnalysisResult(
        tool_version=__version__,
        analyzed_at=datetime.now(UTC).isoformat(timespec="seconds"),
        inputs=[path.name or str(path)] + [doc.path for doc in documents],
        environment=environment,
        documents=documents,
        diagnoses=diagnoses,
        mods=mods if mods else jar_mods,
        error_groups=group_errors(ctx),
        root_causes=find_root_causes(ctx),
        counts={
            "files": len(documents),
            "lines": counts["lines"],
            "fatal": counts["FATAL"],
            "errors": counts["ERROR"],
            "warnings": counts["WARN"],
            "mods": environment.mod_count or len(mods or jar_mods),
            "diagnoses": len(diagnoses),
        },
        notes=notes,
        redacted=options.redact,
        references=[
            {"component": name, "kind": kind, "count": count}
            for (name, kind), count in references.most_common(15)
        ],
    )
    players: set[str] = set()
    for doc in documents:
        players |= doc.player_names
    _apply_redaction(result, Redactor(enabled=options.redact, player_names=players))
    return result


def _apply_redaction(result: AnalysisResult, redactor: Redactor) -> None:
    """Redact every free-text field that ends up in reports."""
    if not redactor.enabled:
        return
    for diagnosis in result.diagnoses:
        diagnosis.explanation = redactor.redact(diagnosis.explanation)
        diagnosis.title = redactor.redact(diagnosis.title)
        for evidence in diagnosis.evidence:
            evidence.text = redactor.redact(evidence.text)
    for evidence in result.root_causes:
        evidence.text = redactor.redact(evidence.text)
    for group in result.error_groups:
        group.example = redactor.redact(group.example)
        group.signature = redactor.redact(group.signature)
    env = result.environment
    for name in ("operating_system", "java_vendor", "gpu"):
        value = getattr(env, name)
        if value:
            setattr(env, name, redactor.redact(value))
    result.notes = redactor.redact_all(result.notes)
    result.inputs = redactor.redact_all(result.inputs)
