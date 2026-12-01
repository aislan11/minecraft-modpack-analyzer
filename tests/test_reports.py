"""Tests for report generation, privacy in outputs, and the CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from modpack_analyzer import __version__
from modpack_analyzer.analyzer import AnalysisOptions, analyze_path
from modpack_analyzer.cli import EXIT_OK, EXIT_USAGE, main
from modpack_analyzer.reports import render_html, render_json, render_markdown, write_reports

PRIVATE = ("alice", "TestPlayer", "0123456789abcdef")


def test_json_report_structure(fixtures: Path) -> None:
    result = analyze_path(fixtures / "forge_1201_missing_dep.log")
    data = json.loads(render_json(result))
    assert data["schema_version"] == 1
    assert data["tool_version"] == __version__
    assert data["environment"]["loader"] == "forge"
    first = data["diagnoses"][0]
    assert set(first) >= {"rule_id", "title", "severity", "confidence", "status", "component", "explanation", "steps", "evidence"}
    assert first["severity"] in {"critical", "high", "medium", "low", "informational"}
    assert data["counts"]["fatal"] == 1


def test_markdown_report_sections(fixtures: Path) -> None:
    md = render_markdown(analyze_path(fixtures / "neoforge_1211_nosuchmethod_crash.txt"))
    for heading in ("# Minecraft Modpack Analyzer report", "## Environment", "## Findings", "## Root exceptions", "## Analysed files"):
        assert heading in md
    assert "NeoForge 21.1.77" in md
    assert "Hypothesis" in md


def test_html_escapes_log_content(analyze_text) -> None:
    result = analyze_text("[10:00:00] [main/ERROR]: Parsing error loading recipe evil:<script>alert(1)</script>\n")
    html = render_html(result)
    assert "<script>alert(1)" not in html
    assert "&lt;script&gt;" in html
    assert html.startswith("<!DOCTYPE html>")
    assert "src=" not in html and 'href="http' not in html  # no external resources


@pytest.mark.parametrize("name", ["forge_1201_missing_dep.log", "hs_err_pid4242.log"])
def test_reports_are_redacted_by_default(fixtures: Path, tmp_path: Path, name: str) -> None:
    result = analyze_path(fixtures / name)
    written = write_reports(result, tmp_path, ["html", "md", "json"])
    assert [p.name for p in written] == ["report.html", "report.md", "report.json"]
    for path in written:
        text = path.read_text(encoding="utf-8")
        for secret in PRIVATE:
            assert secret not in text, (path.name, secret)


def test_player_name_from_jvm_command_line_is_detected(fixtures: Path) -> None:
    from modpack_analyzer.parser import parse_document

    doc = parse_document(fixtures / "hs_err_pid4242.log", "hs_err_pid4242.log")
    assert doc is not None and "TestPlayer" in doc.player_names


def test_no_redact_keeps_details(fixtures: Path) -> None:
    result = analyze_path(fixtures / "forge_1201_missing_dep.log", AnalysisOptions(redact=False))
    assert result.redacted is False
    assert "Redaction was disabled" in render_markdown(result)


def test_empty_result_report(analyze_text) -> None:
    result = analyze_text("[10:00:00] [main/INFO]: all good\n")
    assert "No known problem pattern" in render_markdown(result)
    assert "No known problem pattern" in render_html(result)


# ------------------------------------------------------------------------- CLI


def test_cli_analyze_writes_reports(fixtures: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "out"
    code = main(["analyze", str(fixtures / "forge_1201_oom_crash.txt"), "--output", str(out), "--no-color"])
    assert code == EXIT_OK
    assert sorted(p.name for p in out.iterdir()) == ["report.html", "report.json", "report.md"]
    captured = capsys.readouterr()
    assert "Detected environment" in captured.out
    assert "ran out of memory" in captured.out
    assert "Reports written" in captured.out
    assert "Reading crash" in captured.err or "Reading forge_1201_oom_crash.txt" in captured.err


def test_cli_single_format(fixtures: Path, tmp_path: Path) -> None:
    assert main(["analyze", str(fixtures / "fabric_mixin_failure.log"), "-o", str(tmp_path), "--format", "html", "-q"]) == EXIT_OK
    assert [p.name for p in tmp_path.iterdir()] == ["report.html"]


def test_cli_multiple_formats_comma(fixtures: Path, tmp_path: Path) -> None:
    assert main(["analyze", str(fixtures / "fabric_mixin_failure.log"), "-o", str(tmp_path), "-f", "md,json", "-q"]) == EXIT_OK
    assert sorted(p.name for p in tmp_path.iterdir()) == ["report.json", "report.md"]


def test_cli_bad_format(fixtures: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["analyze", str(fixtures / "fabric_mixin_failure.log"), "-o", str(tmp_path), "-f", "pdf"]) == EXIT_USAGE
    assert "unknown format" in capsys.readouterr().err


def test_cli_missing_path(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["analyze", str(tmp_path / "nope.log")]) == EXIT_USAGE
    assert "Path not found" in capsys.readouterr().err


def test_cli_empty_folder(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["analyze", str(tmp_path), "--no-report"]) == EXIT_USAGE
    assert "Nothing to analyse" in capsys.readouterr().err


def test_cli_crash_reports_folder(fixtures: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = tmp_path / "crash-reports"
    folder.mkdir()
    for i, name in enumerate(["forge_1201_oom_crash.txt", "neoforge_1211_nosuchmethod_crash.txt"]):
        (folder / f"crash-{i}.txt").write_text((fixtures / name).read_text(encoding="utf-8"), encoding="utf-8")
    assert main(["analyze", str(folder), "--no-report", "-q", "--no-color"]) == EXIT_OK
    assert "2 file(s)" in capsys.readouterr().out


def test_cli_version_and_rules(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["version"]) == EXIT_OK
    assert __version__ in capsys.readouterr().out
    assert main(["rules"]) == EXIT_OK
    assert "memory.out_of_memory" in capsys.readouterr().out


def test_cli_without_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == EXIT_USAGE
    assert "usage: mca" in capsys.readouterr().out
