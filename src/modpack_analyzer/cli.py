"""Command-line interface: ``mca analyze``, ``mca rules`` and ``mca version``."""

from __future__ import annotations

import argparse
import os
import platform
import sys
import textwrap
from pathlib import Path
from typing import TextIO

from modpack_analyzer import __version__
from modpack_analyzer.analyzer import AnalysisOptions, InputError, analyze_path
from modpack_analyzer.engine.diagnostic_engine import registered_rules
from modpack_analyzer.models import AnalysisResult, Severity, Status
from modpack_analyzer.reports import FORMATS, write_reports
from modpack_analyzer.reports._text import DISCLAIMER, environment_rows

EXIT_OK = 0
EXIT_INTERNAL_ERROR = 1
EXIT_USAGE = 2

_SEVERITY_COLORS = {
    Severity.CRITICAL: "\033[1;31m",
    Severity.HIGH: "\033[31m",
    Severity.MEDIUM: "\033[33m",
    Severity.LOW: "\033[36m",
    Severity.INFO: "\033[37m",
}
_RESET = "\033[0m"
_BOLD = "\033[1m"
_DIM = "\033[2m"


def _enable_windows_ansi() -> bool:
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except (AttributeError, OSError):
        return False


def _use_color(stream: TextIO, disabled: bool) -> bool:
    if disabled or os.environ.get("NO_COLOR") or not hasattr(stream, "isatty") or not stream.isatty():
        return False
    if platform.system() == "Windows":
        return _enable_windows_ansi()
    return os.environ.get("TERM") != "dumb"


class Console:
    """Small printing helper with optional colours and a quiet mode."""

    def __init__(self, color: bool, quiet: bool, out: TextIO, err: TextIO) -> None:
        self.color = color
        self.quiet = quiet
        self.out = out
        self.err = err

    def style(self, text: str, code: str) -> str:
        return f"{code}{text}{_RESET}" if self.color else text

    def print(self, text: str = "") -> None:
        print(text, file=self.out)

    def progress(self, message: str) -> None:
        if not self.quiet:
            print(self.style(f"  > {message}", _DIM), file=self.err)

    def error(self, message: str) -> None:
        print(self.style("error: ", "\033[1;31m") + message, file=self.err)


def _wrap(text: str, indent: str) -> str:
    return textwrap.fill(text, width=96, initial_indent=indent, subsequent_indent=indent)


def _print_summary(console: Console, result: AnalysisResult, written: list[Path], top: int) -> None:
    c = result.counts
    console.print()
    console.print(console.style("Detected environment", _BOLD))
    for label, value in environment_rows(result.environment):
        console.print(f"  {label:<18} {value}")
    console.print()
    console.print(
        console.style("Scanned", _BOLD)
        + f"  {c['files']} file(s), {c['lines']} lines: {c['fatal']} fatal, {c['errors']} errors, {c['warnings']} warnings"
    )
    console.print()
    if not result.diagnoses:
        console.print("No known problem pattern was found.")
        console.print(_wrap("This does not prove the pack is healthy; see the report for repeated errors.", "  "))
    else:
        console.print(console.style(f"Most likely causes ({len(result.diagnoses)} finding(s))", _BOLD))
        for index, d in enumerate(result.diagnoses[:top], 1):
            tag = console.style(f"[{d.severity.value.upper()}]", _SEVERITY_COLORS[d.severity])
            kind = "confirmed" if d.status is Status.CONFIRMED else "hypothesis"
            console.print(f"{index:>2}. {tag} {d.title}")
            console.print(console.style(f"      confidence {d.confidence.value}, {kind}, component: {d.component}", _DIM))
            console.print(_wrap(d.explanation, "      "))
            if d.steps:
                console.print("      Next steps:")
                for step in d.steps[:3]:
                    console.print(
                        textwrap.fill(step, width=96, initial_indent="      - ", subsequent_indent="        ")
                    )
            console.print()
        if len(result.diagnoses) > top:
            console.print(f"  ...and {len(result.diagnoses) - top} more in the report.")
            console.print()
    console.print(_wrap(DISCLAIMER, ""))
    if written:
        console.print()
        console.print(console.style("Reports written", _BOLD))
        for path in written:
            console.print(f"  {path}")
    if result.notes and not console.quiet:
        console.print()
        console.print(console.style(f"Notes ({len(result.notes)}) are listed in the report.", _DIM))


def _parse_formats(values: list[str] | None) -> list[str]:
    if not values:
        return ["html", "md", "json"]
    formats: list[str] = []
    for value in values:
        for item in value.split(","):
            item = item.strip().lower()
            if item == "markdown":
                item = "md"
            if item == "all":
                return ["html", "md", "json"]
            if item not in FORMATS:
                raise argparse.ArgumentTypeError(f"unknown format '{item}' (choose html, md, json or all)")
            if item not in formats:
                formats.append(item)
    return formats


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser."""
    parser = argparse.ArgumentParser(
        prog="mca",
        description="Minecraft Modpack Analyzer: find out why a modded Minecraft crashed. "
        "Everything runs locally; nothing is uploaded.",
        epilog="Examples:\n  mca analyze ./latest.log\n  mca analyze ./crash-reports/\n"
        "  mca analyze ~/.minecraft --format html\n  mca analyze ./latest.log --output ./reports/",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    analyze = sub.add_parser(
        "analyze",
        help="analyse a log, crash report, or game/instance folder",
        description="Analyse a latest.log, a crash report, a JVM hs_err log, a crash-reports folder, "
        "or a whole game/instance folder (logs, crash reports and mods are found automatically).",
    )
    analyze.add_argument("path", type=Path, help="file or folder to analyse")
    analyze.add_argument(
        "-f",
        "--format",
        action="append",
        metavar="FORMAT",
        help="report format: html, md, json or all (repeat or comma-separate; default: all)",
    )
    analyze.add_argument(
        "-o", "--output", type=Path, default=Path("mca-report"), help="folder for reports (default: ./mca-report)"
    )
    analyze.add_argument("--no-report", action="store_true", help="only print the summary, do not write files")
    analyze.add_argument("--no-redact", action="store_true", help="keep user names, paths and player names in reports")
    analyze.add_argument("--all-crash-reports", action="store_true", help="read every crash report, not only the newest 3")
    analyze.add_argument("--no-mods-scan", action="store_true", help="do not read metadata from jars in the mods folder")
    analyze.add_argument(
        "--max-size", type=int, default=256, metavar="MiB", help="read at most this much of each log (default: 256)"
    )
    analyze.add_argument("--top", type=int, default=5, metavar="N", help="findings shown in the console (default: 5)")
    analyze.add_argument("-q", "--quiet", action="store_true", help="hide progress messages")
    analyze.add_argument("--no-color", action="store_true", help="disable coloured output")

    sub.add_parser("rules", help="list the diagnostic rules")
    sub.add_parser("version", help="show the MCA version")
    parser.add_argument("--version", action="version", version=f"mca {__version__}")
    return parser


def _cmd_analyze(args: argparse.Namespace, console: Console) -> int:
    try:
        formats = _parse_formats(args.format)
    except argparse.ArgumentTypeError as exc:
        console.error(str(exc))
        return EXIT_USAGE
    if args.max_size <= 0:
        console.error("--max-size must be a positive number of MiB")
        return EXIT_USAGE
    options = AnalysisOptions(
        redact=not args.no_redact,
        max_bytes=args.max_size * 1024 * 1024,
        max_crash_reports=None if args.all_crash_reports else 3,
        scan_mods=not args.no_mods_scan,
    )
    console.progress(f"Analysing {args.path} (locally, nothing is uploaded)")
    try:
        result = analyze_path(args.path, options, progress=console.progress)
    except InputError as exc:
        console.error(str(exc))
        console.error("Pass a latest.log, a crash report, a crash-reports folder or a game folder.")
        return EXIT_USAGE
    written: list[Path] = []
    if not args.no_report:
        try:
            written = write_reports(result, args.output, formats)
        except OSError as exc:
            console.error(f"Could not write reports to {args.output}: {exc.strerror or exc}")
            return EXIT_USAGE
    _print_summary(console, result, written, max(args.top, 1))
    return EXIT_OK


def _cmd_rules(console: Console) -> int:
    for rule in registered_rules():
        console.print(console.style(rule.rule_id, _BOLD) + f"  {rule.title}")
        console.print(_wrap(rule.summary, "    "))
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    """Entry point for the ``mca`` command. Returns the process exit code."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")  # type: ignore[union-attr]
            except (ValueError, OSError):
                pass
    parser = build_parser()
    args = parser.parse_args(argv)
    console = Console(
        color=_use_color(sys.stdout, getattr(args, "no_color", False)),
        quiet=getattr(args, "quiet", False),
        out=sys.stdout,
        err=sys.stderr,
    )
    try:
        if args.command == "analyze":
            return _cmd_analyze(args, console)
        if args.command == "rules":
            return _cmd_rules(console)
        if args.command == "version":
            console.print(f"mca {__version__} (Python {platform.python_version()}, {platform.system()})")
            return EXIT_OK
        parser.print_help()
        return EXIT_USAGE
    except KeyboardInterrupt:
        console.error("interrupted")
        return 130
    except Exception as exc:  # noqa: BLE001 - last-resort friendly message
        console.error(f"unexpected internal error: {type(exc).__name__}: {exc}")
        console.error("Please report this bug (see CONTRIBUTING.md); include the command you ran, not your log.")
        return EXIT_INTERNAL_ERROR


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
