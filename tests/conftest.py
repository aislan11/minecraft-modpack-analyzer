"""Shared test helpers."""

from __future__ import annotations

import json
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from modpack_analyzer.analyzer import AnalysisOptions, analyze_path
from modpack_analyzer.models import AnalysisResult, Diagnosis

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures() -> Path:
    """Path to ``tests/fixtures``."""
    return FIXTURES


@pytest.fixture
def analyze_text(tmp_path: Path) -> Callable[..., AnalysisResult]:
    """Write ``text`` to a file in a temp folder and analyse it."""

    def run(text: str, name: str = "latest.log", redact: bool = True) -> AnalysisResult:
        target = tmp_path / name
        target.write_text(text, encoding="utf-8")
        return analyze_path(target, AnalysisOptions(redact=redact))

    return run


def by_rule(result: AnalysisResult, rule_id: str) -> list[Diagnosis]:
    """Diagnoses produced by one rule."""
    return [d for d in result.diagnoses if d.rule_id == rule_id]


def make_jar(folder: Path, name: str, files: dict[str, str]) -> Path:
    """Create a jar (zip) containing the given text files."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    with zipfile.ZipFile(path, "w") as archive:
        for entry, content in files.items():
            archive.writestr(entry, content)
    return path


def fabric_jar(folder: Path, name: str, mod_id: str, version: str, mixins: list[str] | None = None) -> Path:
    """Create a minimal Fabric mod jar."""
    meta = {"schemaVersion": 1, "id": mod_id, "version": version, "name": mod_id.title()}
    if mixins:
        meta["mixins"] = mixins
    return make_jar(folder, name, {"fabric.mod.json": json.dumps(meta)})
