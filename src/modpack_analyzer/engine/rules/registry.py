"""Registry conflicts: duplicate registrations, late registration and missing entries."""

from __future__ import annotations

import re

from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, Rule, register
from modpack_analyzer.engine.rules._helpers import chain_frames, describe_suspect, strong_suspects, suspects_for
from modpack_analyzer.models import Confidence, Diagnosis, Severity, Status

_REGISTERED_TWICE = re.compile(r"The name (?P<id>[\w.\-]+:[\w./\-]+) has been registered twice")
_DUPLICATE_KEY = re.compile(
    r"Adding duplicate (?:key|value) '?(?:ResourceKey\[(?P<registry>[^ \]]+) / )?(?P<id>[\w.\-]+:[\w./\-]+)\]?'? to registry"
)
_FROZEN = re.compile(r"Registry is already frozen(?: \(trying to add key (?P<key>[^)]+)\))?")
_NOT_PRESENT = re.compile(r"Registry Object not present: (?P<id>[\w.\-]+:[\w./\-]+)")
_UNIDENTIFIED = re.compile(r"Unidentified mapping from registry (?P<registry>[\w.\-:]+)")


def _namespace(identifier: str) -> str:
    return identifier.split(":", 1)[0]


@register
class RegistryConflictRule(Rule):
    """Problems with Minecraft's registries of blocks, items, entities..."""

    rule_id = "registry.conflict"
    title = "Registry conflict"
    summary = "Duplicate registry IDs, registration after freezing, missing registry objects and mappings."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        diagnoses: list[Diagnosis] = []

        for pattern in (_REGISTERED_TWICE, _DUPLICATE_KEY):
            for match in ctx.search(pattern, problems_only=False, limit=20):
                identifier = match.match.group("id")
                namespace = _namespace(identifier)
                diagnoses.append(
                    Diagnosis(
                        rule_id=self.rule_id,
                        title=f"'{identifier}' was registered twice",
                        severity=Severity.CRITICAL,
                        confidence=Confidence.HIGH,
                        status=Status.CONFIRMED,
                        component=namespace,
                        explanation=(
                            f"Two registrations used the same ID '{identifier}'. The namespace '{namespace}' "
                            "usually is the mod ID responsible. Causes include the same mod installed twice, "
                            "two mods using the same ID, or a bug in that mod."
                        ),
                        steps=[
                            f"Check whether the mod '{namespace}' is installed twice.",
                            f"Update the mod '{namespace}'.",
                            "If two different mods share the ID, remove one of them and report it to both authors.",
                        ],
                        evidence=[ctx.evidence_for(match)],
                        related_mods=[namespace],
                    )
                )

        frozen = ctx.search(_FROZEN, problems_only=False, limit=10)
        if frozen:
            found = next((f for f in ctx.exceptions() if "already frozen" in f.exception.message), None)
            suspects = strong_suspects(suspects_for(ctx, chain_frames(found))) if found else []
            key = next((m.match.group("key") for m in frozen if m.match.group("key")), None)
            who = f" The stack trace points at {describe_suspect(suspects[0])}." if suspects else ""
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title="A mod registered content after registries were frozen",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.MEDIUM if suspects else Confidence.LOW,
                    status=Status.CONFIRMED,
                    component=(suspects[0].mod_id or suspects[0].key) if suspects else "Registries",
                    explanation=(
                        "Minecraft locks ('freezes') its registries after loading. Something tried to add "
                        + (f"{key} " if key else "an entry ")
                        + "too late. This is a mod bug or a mod built for a different loader version." + who
                    ),
                    steps=[
                        "Update the mod named above (or the mod whose namespace appears in the key).",
                        "Check that the mod is built for your exact loader version.",
                    ],
                    evidence=[ctx.evidence_for(m) for m in frozen],
                    related_mods=[s.mod_id or s.key for s in suspects[:1]],
                )
            )

        for match in ctx.search(_NOT_PRESENT, problems_only=True, limit=20):
            identifier = match.match.group("id")
            namespace = _namespace(identifier)
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"Registry object not present: {identifier}",
                    severity=Severity.HIGH,
                    confidence=Confidence.MEDIUM,
                    status=Status.HYPOTHESIS,
                    component=namespace,
                    explanation=(
                        f"Code tried to use '{identifier}' before it was registered or after it failed to "
                        "register. Often an earlier error stopped the mod from registering its content, so "
                        f"look for errors from '{namespace}' earlier in the log."
                    ),
                    steps=[
                        f"Look for earlier errors mentioning '{namespace}'.",
                        f"Update '{namespace}' and the mods that depend on it.",
                    ],
                    evidence=[ctx.evidence_for(match)],
                    related_mods=[namespace],
                )
            )

        unidentified = ctx.search(_UNIDENTIFIED, problems_only=True, limit=10)
        if unidentified:
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title="The world references content from mods that are no longer installed",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.MEDIUM,
                    status=Status.CONFIRMED,
                    component="World save",
                    explanation=(
                        "The world contains blocks, items or other entries the current mod set does not "
                        "provide. Loading it can delete that content."
                    ),
                    steps=[
                        "Back up the world before opening it.",
                        "Reinstall the mods that were removed if you want to keep their content.",
                    ],
                    evidence=[ctx.evidence_for(m) for m in unidentified],
                )
            )
        return diagnoses
