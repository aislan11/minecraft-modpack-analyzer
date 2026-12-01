"""Minecraft Modpack Analyzer (MCA).

An offline diagnostic engine that reads Minecraft ``latest.log`` files, crash
reports and JVM fatal-error logs, and explains the most likely reasons a
modded game failed.

Typical library use::

    from modpack_analyzer import analyze_path

    result = analyze_path("path/to/.minecraft")
    for diagnosis in result.diagnoses:
        print(diagnosis.severity.value, diagnosis.title)
"""

from __future__ import annotations

__version__ = "0.1.0"

from modpack_analyzer.analyzer import AnalysisOptions, analyze_path  # noqa: E402

__all__ = ["AnalysisOptions", "__version__", "analyze_path"]
