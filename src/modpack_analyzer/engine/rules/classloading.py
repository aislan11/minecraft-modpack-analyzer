"""Class loading and linkage errors.

* ``ClassNotFoundException`` / ``NoClassDefFoundError``: code refers to a
  class that is not available (missing dependency or wrong version).
* ``NoSuchMethodError`` / ``NoSuchFieldError`` / ``AbstractMethodError`` /
  ``IncompatibleClassChangeError``: the class exists but is a different
  version than the calling code was built against.

Only exceptions logged at ERROR or FATAL level are considered: many mods log
harmless ``ClassNotFoundException`` warnings while probing for optional
integrations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, FoundException, Rule, register
from modpack_analyzer.engine.rules._helpers import (
    chain_frames,
    describe_suspect,
    known_library_for,
    platform_owner,
    strong_suspects,
    suspects_for,
)
from modpack_analyzer.models import Confidence, Diagnosis, Evidence, Severity, Status

_CLASS_IN_MESSAGE = re.compile(r"(?:Could not initialize class )?(?P<cls>[A-Za-z_$][\w$]*(?:[./][A-Za-z_$][\w$]*)+)")
_QUOTED_MEMBER = re.compile(r"'(?:\S+ )?(?P<owner>[\w.$]+)\.(?P<name>[\w$<>]+)(?:\((?P<args>[^)]*)\))?")
_OLD_MEMBER = re.compile(r"(?P<owner>[\w.$/]+)\.(?P<name>[\w$<>]+)(?:\(|:|$)")


@dataclass
class _ClassProblem:
    cls: str
    kinds: set[str] = field(default_factory=set)
    occurrences: list[FoundException] = field(default_factory=list)
    initialisation_failure: bool = False


def _relevant(found: FoundException) -> bool:
    return found.entry.level in ("ERROR", "FATAL")


def _collect_missing_classes(ctx: AnalysisContext) -> dict[str, _ClassProblem]:
    problems: dict[str, _ClassProblem] = {}
    for found in ctx.exceptions():
        if not _relevant(found):
            continue
        kind = found.exception.simple_type
        if kind not in ("ClassNotFoundException", "NoClassDefFoundError"):
            continue
        match = _CLASS_IN_MESSAGE.search(found.exception.message)
        if not match:
            continue
        cls = match.group("cls").replace("/", ".")
        problem = problems.setdefault(cls, _ClassProblem(cls))
        problem.kinds.add(kind)
        problem.occurrences.append(found)
        if found.exception.message.startswith("Could not initialize class"):
            problem.initialisation_failure = True
    return problems


def _suspect_text(ctx: AnalysisContext, problem: _ClassProblem) -> tuple[str, list[str]]:
    frames = [f for found in problem.occurrences for f in chain_frames(found)]
    suspects = strong_suspects(suspects_for(ctx, frames))
    if not suspects:
        return "", []
    best = suspects[0]
    return (
        f" The code asking for it comes from {describe_suspect(best)}.",
        [best.mod_id or best.key] if best.kind != "package" else [],
    )


def _missing_class_diagnosis(rule: Rule, ctx: AnalysisContext, problem: _ClassProblem, kind_label: str) -> Diagnosis:
    cls = problem.cls
    owner = platform_owner(cls)
    library = known_library_for(cls)
    who, related = _suspect_text(ctx, problem)
    evidence = [ctx.evidence_for_exception(f) for f in problem.occurrences]
    if problem.initialisation_failure:
        return Diagnosis(
            rule_id=rule.rule_id,
            title=f"Class {cls} failed to initialise earlier",
            severity=Severity.HIGH,
            confidence=Confidence.MEDIUM,
            status=Status.HYPOTHESIS,
            component=library[1] if library else (owner or cls.rsplit(".", 1)[0]),
            explanation=(
                f"'Could not initialize class {cls}' means the class exists but its setup code crashed "
                "earlier. The real error is an earlier ExceptionInInitializerError or exception in the log."
                + who
            ),
            steps=[
                "Search the log above this error for 'ExceptionInInitializerError' or the first error "
                f"mentioning {cls.rsplit('.', 1)[-1]}; that earlier error is the real cause.",
                "Fix that earlier error first; this one usually disappears with it.",
            ],
            evidence=evidence,
            related_mods=related,
        )
    if library:
        mod_id, display = library
        return Diagnosis(
            rule_id=rule.rule_id,
            title=f"Missing class from {display}: {cls}",
            severity=Severity.HIGH,
            confidence=Confidence.MEDIUM,
            status=Status.HYPOTHESIS,
            component=mod_id,
            explanation=(
                f"Java could not find {cls} ({kind_label}). That package normally belongs to {display}, "
                f"so {display} is probably missing or is a different version than required." + who
            ),
            steps=[
                f"Install {display} (or update it) for your Minecraft version and mod loader.",
                "If it is installed, check that its version matches what the other mods require.",
            ],
            evidence=evidence,
            related_mods=[mod_id, *related],
        )
    if owner:
        return Diagnosis(
            rule_id=rule.rule_id,
            title=f"A mod refers to {owner} code that does not exist: {cls}",
            severity=Severity.HIGH,
            confidence=Confidence.MEDIUM,
            status=Status.HYPOTHESIS,
            component=related[0] if related else owner,
            explanation=(
                f"Java could not find {cls} ({kind_label}), which would be part of {owner}. A mod is "
                f"most likely built for a different Minecraft or loader version." + who
            ),
            steps=[
                "Make sure every mod is the build for your exact Minecraft version and mod loader.",
                "Make sure you are not mixing Forge, NeoForge and Fabric mods (unless you use a "
                "compatibility layer on purpose).",
                "Update the mod named above, or remove it to confirm.",
            ],
            evidence=evidence,
            related_mods=related,
        )
    return Diagnosis(
        rule_id=rule.rule_id,
        title=f"Missing class: {cls}",
        severity=Severity.HIGH,
        confidence=Confidence.LOW if not related else Confidence.MEDIUM,
        status=Status.HYPOTHESIS,
        component=related[0] if related else cls.rsplit(".", 1)[0],
        explanation=(
            f"Java could not find {cls} ({kind_label}). A library or mod that provides this class is "
            "probably missing, or the mod using it was built for another version." + who
        ),
        steps=[
            "Check the download page of the mod named above for required libraries.",
            f"Search for the package name '{cls.rsplit('.', 1)[0]}' to find which mod provides it.",
            "Update the involved mods so their versions match each other.",
        ],
        evidence=evidence,
        related_mods=related,
    )


@register
class ClassNotFoundRule(Rule):
    """``ClassNotFoundException`` not already explained by ``NoClassDefFoundError``."""

    rule_id = "classloading.class_not_found"
    title = "Class not found"
    summary = "ERROR/FATAL ClassNotFoundException with known-library and platform attribution."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        return [
            _missing_class_diagnosis(self, ctx, problem, "ClassNotFoundException")
            for problem in _collect_missing_classes(ctx).values()
            if problem.kinds == {"ClassNotFoundException"}
        ]


@register
class NoClassDefFoundRule(Rule):
    """``NoClassDefFoundError`` (including 'Could not initialize class')."""

    rule_id = "classloading.no_class_def_found"
    title = "Class definition not found"
    summary = "ERROR/FATAL NoClassDefFoundError, including static-initialisation failures."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        return [
            _missing_class_diagnosis(self, ctx, problem, "NoClassDefFoundError")
            for problem in _collect_missing_classes(ctx).values()
            if "NoClassDefFoundError" in problem.kinds
        ]


_LINKAGE_TYPES = ("NoSuchMethodError", "NoSuchFieldError", "AbstractMethodError", "IncompatibleClassChangeError")


@register
class NoSuchMethodRule(Rule):
    """Binary incompatibility between a mod and the code it calls."""

    rule_id = "linkage.no_such_member"
    title = "Incompatible mod version (missing method or field)"
    summary = "NoSuchMethodError, NoSuchFieldError, AbstractMethodError, IncompatibleClassChangeError."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        grouped: dict[str, list[FoundException]] = {}
        for found in ctx.exceptions():
            if not _relevant(found) or found.exception.simple_type not in _LINKAGE_TYPES:
                continue
            grouped.setdefault(found.exception.header(), []).append(found)

        diagnoses: list[Diagnosis] = []
        for occurrences in grouped.values():
            exc = occurrences[0].exception
            message = exc.message
            member = _QUOTED_MEMBER.search(message) or _OLD_MEMBER.search(message)
            owner_cls = member.group("owner").replace("/", ".") if member else None
            member_name = member.group("name") if member else None
            frames = [f for found in occurrences for f in chain_frames(found)]
            # The caller is the first non-platform frame: the code expecting the member.
            suspects = strong_suspects(suspects_for(ctx, frames))
            caller = suspects[0] if suspects else None
            owner_platform = platform_owner(owner_cls) if owner_cls else None
            owner_library = known_library_for(owner_cls) if owner_cls else None
            if owner_platform:
                owner_text = f"{owner_platform} ({owner_cls})"
            elif owner_library:
                owner_text = f"{owner_library[1]} ({owner_cls})"
            elif owner_cls:
                owner_text = owner_cls
            else:
                owner_text = "another component"
            caller_text = describe_suspect(caller) if caller else "a mod (the stack trace did not identify which)"
            related = [caller.mod_id or caller.key] if caller and caller.kind != "package" else []
            if owner_library:
                related.append(owner_library[0])
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"{exc.simple_type}: code expects '{member_name or '?'}' in {owner_text}",
                    severity=Severity.HIGH,
                    confidence=Confidence.MEDIUM if caller else Confidence.LOW,
                    status=Status.HYPOTHESIS,
                    component=(caller.mod_id or caller.key) if caller else (owner_library[0] if owner_library else owner_text),
                    explanation=(
                        f"{caller_text[0].upper() + caller_text[1:]} tried to use '{member_name or 'a member'}' of "
                        f"{owner_text}, but that version of the code does not have it. The two were built "
                        "for different versions of each other: one of them is outdated or made for another "
                        "Minecraft/loader version."
                    ),
                    steps=[
                        "Update the mod that made the call and the library or mod it calls, so both match.",
                        "Check that both are built for your exact Minecraft version and loader version.",
                        "If updating is not possible, roll back the mod you updated most recently.",
                    ],
                    evidence=[ctx.evidence_for_exception(f) for f in occurrences]
                    + (
                        [Evidence(source=occurrences[0].document.path, text=f"Calling frame: {caller_frame.raw}")]
                        if (caller_frame := next((f for f in frames if not f.is_platform), None))
                        else []
                    ),
                    related_mods=related,
                )
            )
        return diagnoses
