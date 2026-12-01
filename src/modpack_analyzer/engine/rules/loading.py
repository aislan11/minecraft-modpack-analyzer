"""Mod loading failures reported by the loader with the failing mod's ID."""

from __future__ import annotations

import re

from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, Rule, register
from modpack_analyzer.models import Confidence, Diagnosis, Evidence, Severity, Status

# (pattern, phase description). Each pattern has a "mod" group.
_NAMED_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"Could not execute entrypoint stage '(?P<stage>[\w\-]+)' due to errors, provided by '(?P<mod>[\w\-.]+)'"
        ),
        "while running its startup code (entrypoint)",
    ),
    (
        re.compile(r"LoaderExceptionModCrash: Caught exception from (?P<name>.+?) \((?P<mod>[\w\-.]+)\)"),
        "while loading",
    ),
    (
        re.compile(r"Failed to create mod instance\. ModID: (?P<mod>[\w\-.]+)"),
        "while creating the mod (constructor)",
    ),
    (
        re.compile(r"Caught exception during event (?P<event>[\w.$]+) dispatch for modid (?P<mod>[\w\-.]+)"),
        "while handling a loading event",
    ),
    (
        re.compile(r"(?P<name>[^\t\[\]]+?) \((?P<mod>[\w\-.]+)\) encountered an error during the (?P<phase>[\w_]+) event phase"),
        "during a loading phase",
    ),
    (
        re.compile(r"(?P<name>[^\t\[\]]+?) \((?P<mod>[\w\-.]+)\) has failed to load correctly"),
        "while loading",
    ),
)
_GENERIC = re.compile(
    r"Mod Loading has failed|LoadingFailedException|ModLoadingException|There was a severe problem during mod loading"
)
_NOT_MODS = {"minecraft", "forge", "neoforge", "fml", "java"}


@register
class ModLoadingFailureRule(Rule):
    """The loader names a mod that failed during loading."""

    rule_id = "loading.mod_failure"
    title = "A mod failed to load"
    summary = "Fabric entrypoint failures, Forge/NeoForge mod construction and event-phase errors, Forge 1.12.2 mod crashes."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        by_mod: dict[str, tuple[list[Evidence], str]] = {}
        for pattern, phase in _NAMED_PATTERNS:
            for match in ctx.search(pattern, problems_only=False):
                mod = match.match.group("mod")
                if mod in _NOT_MODS:
                    continue
                stage = match.match.groupdict().get("phase") or match.match.groupdict().get("stage")
                described = f"{phase} ({stage})" if stage else phase
                evidence, existing_phase = by_mod.get(mod, ([], described))
                evidence.append(ctx.evidence_for(match))
                by_mod[mod] = (evidence, existing_phase)

        diagnoses: list[Diagnosis] = []
        for mod, (evidence, phase) in by_mod.items():
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"Mod '{mod}' failed to load",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component=mod,
                    explanation=(
                        f"The mod loader reports that '{mod}' crashed {phase}. This tells you where the "
                        "crash happened; the underlying reason is the exception shown in the log right after "
                        "this message (other findings in this report may explain it). Sometimes the mod is "
                        "only a victim, for example of a missing dependency or an incompatible version of "
                        "another mod."
                    ),
                    steps=[
                        f"Read the 'Caused by' lines below the evidence: they say why '{mod}' failed.",
                        f"Update '{mod}' to the newest build for your Minecraft and loader version.",
                        f"Temporarily remove '{mod}' (and mods that depend on it) to confirm it is involved.",
                        f"If it still fails with the newest version, report it to the author of '{mod}' and "
                        "attach the full log.",
                    ],
                    evidence=evidence,
                    related_mods=[mod],
                )
            )

        if not diagnoses:
            generic = ctx.search(_GENERIC, problems_only=True, limit=5)
            if generic:
                diagnoses.append(
                    Diagnosis(
                        rule_id=self.rule_id,
                        title="Mod loading failed",
                        severity=Severity.CRITICAL,
                        confidence=Confidence.MEDIUM,
                        status=Status.CONFIRMED,
                        component="mod loading",
                        explanation=(
                            "The mod loader stopped during mod loading, but the log excerpt does not name the "
                            "failing mod. Other findings in this report may identify the cause."
                        ),
                        steps=[
                            "Look at the lines just after the evidence for the first error and 'Caused by'.",
                            "If several errors are listed, fix missing dependencies first.",
                        ],
                        evidence=[ctx.evidence_for(m) for m in generic],
                    )
                )
        return diagnoses
