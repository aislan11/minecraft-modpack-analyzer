"""Report writers (JSON, Markdown, HTML)."""

from __future__ import annotations

from pathlib import Path

from modpack_analyzer.models import AnalysisResult
from modpack_analyzer.reports.html_report import render_html
from modpack_analyzer.reports.json_report import render_json
from modpack_analyzer.reports.markdown_report import render_markdown

FORMATS = {"json": ("report.json", render_json), "md": ("report.md", render_markdown), "html": ("report.html", render_html)}

__all__ = ["FORMATS", "render_html", "render_json", "render_markdown", "write_reports"]


def write_reports(result: AnalysisResult, output_dir: Path, formats: list[str]) -> list[Path]:
    """Write the requested report formats into ``output_dir`` and return their paths."""
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for fmt in formats:
        file_name, renderer = FORMATS[fmt]
        target = output_dir / file_name
        target.write_text(renderer(result), encoding="utf-8", newline="\n")
        written.append(target)
    return written
