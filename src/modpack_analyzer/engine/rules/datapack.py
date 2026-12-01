"""Datapack and data-driven content loading errors (recipes, tags, loot tables, worldgen)."""

from __future__ import annotations

import re
from collections import Counter

from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, Rule, register
from modpack_analyzer.models import Confidence, Diagnosis, Severity, Status

_FATAL = re.compile(
    r"Failed to load datapacks, can't proceed with server load"
    r"|Errors in currently selected data packs prevented the world from loading"
    r"|Failed to load data packs"
)
_PARSE = re.compile(
    r"(?:Couldn't parse data file (?P<id>[\w.\-]+:[\w./\-]+)"
    r"|Parsing error loading recipe (?P<recipe>[\w.\-]+:[\w./\-]+)"
    r"|Couldn't load tag (?P<tag>#?[\w.\-]+:[\w./\-]+) as it is missing following references"
    r"|Couldn't parse (?:loot table|element|advancement) (?P<other>[\w.\-]+:[\w./\-]+)"
    r"|Failed to load function (?P<func>[\w.\-]+:[\w./\-]+))"
)
_UNKNOWN_KEY = re.compile(r"Unknown registry key in ResourceKey\[(?P<registry>[^\]]+)\]: (?P<key>[\w.\-]+:[\w./\-]+)")


def _namespace(identifier: str) -> str:
    return identifier.lstrip("#").split(":", 1)[0]


@register
class DatapackRule(Rule):
    """Fatal datapack failures and bulk data file parse errors."""

    rule_id = "data.datapack"
    title = "Datapack loading error"
    summary = "Fatal datapack load failures, unknown worldgen registry keys, recipe/tag/data parse errors."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        diagnoses: list[Diagnosis] = []
        parse_matches = ctx.search(_PARSE, problems_only=True, limit=500)
        namespaces = Counter(
            _namespace(next(g for g in m.match.groups() if g)) for m in parse_matches
        )
        unknown_keys = ctx.search(_UNKNOWN_KEY, problems_only=False, limit=50)

        fatal = ctx.search(_FATAL, problems_only=False, limit=5)
        if fatal or unknown_keys:
            involved = sorted({_namespace(m.match.group("key")) for m in unknown_keys})
            hint = (
                f" Unknown keys come from the namespace(s) {', '.join(involved)}; a namespace is usually "
                "the ID of the mod or datapack that defines or references the content."
                if involved
                else ""
            )
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title="Datapacks failed to load, so the world could not load",
                    severity=Severity.CRITICAL if fatal else Severity.HIGH,
                    confidence=Confidence.HIGH if fatal else Confidence.MEDIUM,
                    status=Status.CONFIRMED,
                    component=involved[0] if len(involved) == 1 else "Datapacks",
                    explanation=(
                        "Minecraft could not load the world's data packs (which include data from mods). "
                        "This often happens after removing or updating a mod that added world generation "
                        "or other data the world still references." + hint
                    ),
                    steps=[
                        "Back up the world before changing anything.",
                        "If you recently removed or updated a mod, put the previous version back and test.",
                        "Check the world's 'datapacks' folder for datapacks made for another Minecraft version.",
                        "Look at the first data error in the log: it usually names the broken file.",
                    ],
                    evidence=[ctx.evidence_for(m) for m in [*fatal, *unknown_keys]],
                )
            )

        if parse_matches:
            top = ", ".join(f"{ns} ({count})" for ns, count in namespaces.most_common(5))
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"{len(parse_matches)} data file(s) failed to load (recipes, tags or other data)",
                    severity=Severity.LOW if not fatal else Severity.MEDIUM,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component=namespaces.most_common(1)[0][0],
                    explanation=(
                        "Some recipes, tags or other data files could not be read. Most namespaces are mod "
                        f"IDs or datapack names; the most affected are: {top}. Often these errors are "
                        "harmless (for example recipes for optional mods that are not installed), but they "
                        "can explain missing recipes or items."
                    ),
                    steps=[
                        "If the game works and nothing seems missing, these messages can usually be ignored.",
                        "If recipes or items are missing, update the mod or datapack whose namespace appears "
                        "most often.",
                        "Check that datapacks and KubeJS/CraftTweaker scripts match your mod versions.",
                    ],
                    evidence=[ctx.evidence_for(m) for m in parse_matches[:5]],
                )
            )
        return diagnoses
