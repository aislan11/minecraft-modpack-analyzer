"""Duplicate mods: the same mod ID installed more than once."""

from __future__ import annotations

import re
from collections import defaultdict

from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, Rule, register
from modpack_analyzer.models import Confidence, Diagnosis, Evidence, Severity, Status

_FORGE_112 = re.compile(r"Found a duplicate mod (?P<id>[\w\-.]+) at \[(?P<files>[^\]]*)\]")
_FORGE_MODERN = re.compile(r"Mod ID: '(?P<id>[^']+)' from mod files: (?P<files>.+)$")
_FORGE_SELECTING = re.compile(r"Found (?P<n>\d+) mods for first modid (?P<id>[\w\-.]+), selecting most recent")
_FABRIC = re.compile(
    r"(?:Mod ID '?(?P<id>[a-z][\w\-.]*)'? (?:is present multiple times|found in multiple mod files))"
    r"|(?:[Dd]uplicate mod(?: ID)?:? '?(?P<id2>[a-z][\w\-.]*)'?)"
)
_EXCEPTION = re.compile(r"DuplicateModsFoundException|ModResolutionException: Duplicate")

_STEPS = [
    "Open your mods folder and remove all but one copy of this mod (keep the newest version made "
    "for your Minecraft version).",
    "Watch for renamed copies such as 'mod (1).jar' created by browsers when downloading twice.",
    "Some launchers update mods by adding new files: check that old versions were removed.",
]


@register
class DuplicateModsRule(Rule):
    """Same mod installed twice, reported by the loader or found in jar metadata."""

    rule_id = "mods.duplicate"
    title = "Duplicate mod"
    summary = "Loader duplicate-mod messages and identical mod IDs found in several jars."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        found: dict[str, list[Evidence]] = defaultdict(list)
        severities: dict[str, Severity] = {}

        for pattern in (_FORGE_112, _FORGE_MODERN, _FABRIC):
            for match in ctx.search(pattern, problems_only=False):
                mod_id = match.match.groupdict().get("id") or match.match.groupdict().get("id2")
                if not mod_id:
                    continue
                found[mod_id].append(ctx.evidence_for(match))
                severities[mod_id] = Severity.CRITICAL
        for match in ctx.search(_FORGE_SELECTING, problems_only=False):
            mod_id = match.match.group("id")
            found[mod_id].append(ctx.evidence_for(match))
            severities.setdefault(mod_id, Severity.MEDIUM)

        by_id: dict[str, set[str]] = defaultdict(set)
        for mod in ctx.jar_mods:
            if mod.file_name:
                by_id[mod.mod_id].add(mod.file_name)
        for mod_id, files in by_id.items():
            if len(files) > 1:
                found[mod_id].append(
                    Evidence(
                        source="mods folder",
                        text=f"Mod ID '{mod_id}' is declared by: {', '.join(sorted(files))}",
                    )
                )
                severities[mod_id] = min(
                    severities.get(mod_id, Severity.HIGH), Severity.HIGH, key=lambda s: s.rank
                )

        diagnoses: list[Diagnosis] = []
        for mod_id, evidence in found.items():
            severity = severities[mod_id]
            only_selected = severity is Severity.MEDIUM
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"Mod '{mod_id}' is installed more than once",
                    severity=severity,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component=mod_id,
                    explanation=(
                        f"More than one file provides the mod ID '{mod_id}'. "
                        + (
                            "Forge picked the newest one and continued, but keeping duplicates can load "
                            "the wrong version and should be cleaned up."
                            if only_selected
                            else "Mod loaders refuse to load or behave unpredictably with duplicate mods."
                        )
                    ),
                    steps=list(_STEPS),
                    evidence=evidence,
                )
            )

        if not diagnoses:
            generic = ctx.search(_EXCEPTION, problems_only=False, limit=3)
            if generic:
                diagnoses.append(
                    Diagnosis(
                        rule_id=self.rule_id,
                        title="The loader found duplicate mods",
                        severity=Severity.CRITICAL,
                        confidence=Confidence.HIGH,
                        status=Status.CONFIRMED,
                        component="mods folder",
                        explanation=(
                            "The loader stopped because some mods are installed more than once, but the "
                            "log excerpt did not name them. Look at the lines around the evidence."
                        ),
                        steps=list(_STEPS),
                        evidence=[ctx.evidence_for(m) for m in generic],
                    )
                )
        return diagnoses
