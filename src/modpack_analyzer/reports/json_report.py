"""Machine-readable JSON report (``report.json``).

The top-level ``schema_version`` is incremented whenever a field is removed
or changes meaning; new fields may be added without a bump.
"""

from __future__ import annotations

import json

from modpack_analyzer.models import AnalysisResult


def render_json(result: AnalysisResult) -> str:
    """Serialise ``result`` to pretty-printed JSON."""
    return json.dumps(result.to_dict(), indent=2, ensure_ascii=False) + "\n"
