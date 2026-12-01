"""Resource problems: missing textures/models and texture atlas (stitching) failures."""

from __future__ import annotations

import re
from collections import Counter

from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, Rule, register
from modpack_analyzer.models import Confidence, Diagnosis, DocumentKind, Evidence, Severity, Status

_STITCH = re.compile(r"StitcherException|Unable to fit: ")
_UNABLE_TO_FIT = re.compile(r"Unable to fit: (?P<id>[\w.\-]+:[\w./\-]+)")
_MISSING = re.compile(
    r"(?:Unable to load model: '?(?P<a>[\w.\-]+:[\w./\-#=,]+)'?(?: referenced from: (?P<ref>[\w.\-]+):)?"
    r"|Missing textures in model (?P<b>[\w.\-]+:[\w./\-#=,]+)"
    r"|Using missing texture, unable to load (?P<c>[\w.\-]+:[\w./\-]+)"
    r"|Failed to load texture:? (?P<d>[\w.\-]+:[\w./\-]+)"
    r"|Exception loading blockstate definition: '?(?P<e>[\w.\-]+:[\w./\-]+)"
    r"|Exception loading model for variant (?P<f>[\w.\-]+:[\w./\-#=,]+)"
    r"|Unable to parse metadata from (?P<g>[\w.\-]+:[\w./\-]+))"
)


def _namespace(identifier: str) -> str:
    return identifier.lstrip("#").split(":", 1)[0]


@register
class MissingAssetsRule(Rule):
    """Texture atlas failures (fatal) and missing textures or models (cosmetic)."""

    rule_id = "resources.missing_assets"
    title = "Texture or model problem"
    summary = "Texture atlas stitching failures (textures too large for the GPU) and missing textures, models or blockstates grouped by namespace."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        diagnoses: list[Diagnosis] = []
        stitch = ctx.search(_STITCH, problems_only=False, limit=5)
        atlas = [
            d
            for d in ctx.documents
            if d.kind is DocumentKind.CRASH_REPORT and d.crash_description and d.crash_description.startswith("Stitching")
        ]
        if stitch or atlas:
            namespaces = [_namespace(m.match.group("id")) for m in ctx.search(_UNABLE_TO_FIT, problems_only=False, limit=5)]
            evidence = [ctx.evidence_for(m) for m in stitch]
            evidence += [Evidence(source=d.path, text=f"Description: {d.crash_description}") for d in atlas]
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title="Textures are too large for the graphics card (texture atlas)",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component=namespaces[0] if namespaces else "Resource pack / textures",
                    explanation=(
                        "The game could not build its texture atlas: there are too many textures, or textures too "
                        "large, for the maximum texture size of your graphics card."
                        + (f" The first one that did not fit is from the namespace '{namespaces[0]}'." if namespaces else "")
                    ),
                    steps=[
                        "Use a lower-resolution resource pack (for example 16x or 32x instead of 128x or 512x).",
                        "Disable resource packs and test again.",
                        "Lower 'Mipmap Levels' in the video settings.",
                    ],
                    evidence=evidence,
                )
            )

        missing = ctx.search(_MISSING, problems_only=True, limit=500)
        if missing:
            # "Unable to load model X referenced from: Y" is Y's problem (the model that points at X).
            counts = Counter(
                m.match.group("ref") or _namespace(next(g for g in m.match.groups() if g)) for m in missing
            )
            top = ", ".join(f"{ns} ({n})" for ns, n in counts.most_common(5))
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"{len(missing)} texture(s) or model(s) failed to load",
                    severity=Severity.LOW,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component=counts.most_common(1)[0][0],
                    explanation=(
                        "Some textures or models did not load (they show as purple and black in game). Namespaces "
                        f"are usually the ID of the mod or resource pack; the most affected are: {top}. This rarely "
                        "crashes the game on its own."
                    ),
                    steps=[
                        "Update the mod or resource pack whose namespace appears most often.",
                        "Disable resource packs made for another Minecraft version.",
                        "If the game works and nothing looks wrong, these messages can be ignored.",
                    ],
                    evidence=[ctx.evidence_for(m) for m in missing[:5]],
                )
            )
        return diagnoses
