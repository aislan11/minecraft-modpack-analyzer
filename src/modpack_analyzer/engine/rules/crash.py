"""Crash-level analysis: stack-trace suspects and a fallback for unknown crashes.

These rules run after the specific rules (higher :attr:`Rule.order`).
"""

from __future__ import annotations

import re

from modpack_analyzer.engine.diagnostic_engine import (
    AnalysisContext,
    FoundException,
    Rule,
    register,
    severity_at_least,
)
from modpack_analyzer.engine.rules._helpers import chain_frames, describe_suspect, strong_suspects, suspects_for
from modpack_analyzer.models import Confidence, Diagnosis, DocumentKind, Evidence, Severity, Status
from modpack_analyzer.utils.stacktrace import root_cause


def _crash_exceptions(ctx: AnalysisContext) -> list[FoundException]:
    """Top-level exceptions of crash reports; FATAL log exceptions if there is no crash report."""
    top = [f for f in ctx.exceptions() if not f.exception.is_cause]
    crash = [f for f in top if f.document.kind is DocumentKind.CRASH_REPORT]
    if crash:
        return crash
    return [f for f in top if f.entry.level == "FATAL" and f.document.kind is not DocumentKind.JVM_CRASH]


_WATCHDOG = re.compile(
    r"\b(?:Watchdog detected that a single server tick took \d+(?:\.\d+)? seconds"
    r"|A single server tick took \d+(?:\.\d+)? seconds \(should be max [\d.]+\))",
    re.IGNORECASE,
)


@register
class ServerTickWatchdogRule(Rule):
    """A Minecraft server tick exceeded the watchdog's time limit."""

    rule_id = "performance.tick_watchdog"
    title = "The server watchdog detected a stalled tick"
    summary = "Detects an explicit server watchdog timeout without blaming a mod from the thread dump."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        matches = ctx.search(_WATCHDOG, limit=5)
        if not matches:
            return []
        return [
            Diagnosis(
                rule_id=self.rule_id,
                title=self.title,
                severity=Severity.CRITICAL,
                confidence=Confidence.HIGH,
                status=Status.CONFIRMED,
                component="Server tick",
                explanation=(
                    "The server watchdog reports that a tick took too long. This confirms the stall, "
                    "not its root cause or that any mod in the thread dump caused it."
                ),
                steps=[
                    "Keep the full crash report and the preceding lines in latest.log.",
                    "If the lag is repeatable, profile the server during the slowdown and compare multiple samples.",
                    "Test changes on a backup copy of the world.",
                ],
                evidence=[ctx.evidence_for(m) for m in matches],
            )
        ]


@register
class StackTraceSuspectsRule(Rule):
    """Mods whose code or mixins appear in the crash stack trace."""

    rule_id = "crash.stack_trace_suspects"
    title = "Mods involved in the crash stack trace"
    summary = "Ranks mods referenced by module names, jar names or mixin configs in crash stack traces; reports the loader's own Suspected Mods line."
    order = 90

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        diagnoses: list[Diagnosis] = []
        for found in _crash_exceptions(ctx)[:3]:
            frames = chain_frames(found)
            suspects = strong_suspects(suspects_for(ctx, frames))
            if not suspects:
                continue
            best = suspects[0]
            others = [s for s in suspects[1:4]]
            cause = root_cause(found.chain) or found.exception
            evidence = [ctx.evidence_for_exception(found)]
            for frame in frames:
                if frame.is_platform:
                    continue
                evidence.append(ctx.evidence(found.document, None, frame.raw))
                if len(evidence) >= 4:
                    break
            many = len(suspects) > 1
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"Crash stack trace involves {best.mod_id or best.key}",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.MEDIUM if best.kind in ("mod", "jar") and not many else Confidence.LOW,
                    status=Status.HYPOTHESIS,
                    component=best.mod_id or best.key,
                    explanation=(
                        f"The crash ({cause.simple_type}) passed through {describe_suspect(best)}, referenced "
                        f"{best.count} time(s)."
                        + (
                            " Also referenced: " + "; ".join(describe_suspect(s) for s in others) + "."
                            if others
                            else ""
                        )
                        + " Appearing in a stack trace shows the code was running when the crash happened, "
                        "not that it caused it: another mod may have passed it bad data."
                    ),
                    steps=[
                        f"Update {best.mod_id or best.key} to the newest version for your game version.",
                        f"Temporarily remove {best.mod_id or best.key} (and mods depending on it) and test.",
                        "If the crash continues, test the other mods listed here the same way.",
                    ],
                    evidence=evidence,
                    related_mods=[s.mod_id or s.key for s in suspects[:4]],
                )
            )

        for doc in ctx.documents:
            text = (doc.suspected_mods_text or "").strip()
            if not text or text.upper().startswith("NONE"):
                continue
            first_line = text.splitlines()[0]
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"The mod loader suspects: {first_line}",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.MEDIUM,
                    status=Status.HYPOTHESIS,
                    component=first_line.split("(")[-1].split(")")[0] if "(" in first_line else first_line,
                    explanation=(
                        "The crash report contains a 'Suspected Mods' line written by the mod loader, based "
                        "on which mods appear in the stack trace. It is a useful hint, not proof."
                    ),
                    steps=[
                        "Update the suspected mod, then test again.",
                        "Report the crash to that mod's author if it persists, attaching the crash report.",
                    ],
                    evidence=[Evidence(source=doc.path, text="Suspected Mods: " + text.replace("\n", " | ")[:390])],
                )
            )
        return diagnoses


@register
class UnclassifiedCrashRule(Rule):
    """Fallback when the game crashed but no specific rule explains it."""

    rule_id = "crash.unclassified"
    title = "Crash without a recognised cause"
    summary = "Reports the crash description and root exception when no specific rule matched."
    order = 100

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        specific = [d for d in ctx.findings if d.rule_id != "crash.stack_trace_suspects"]
        if severity_at_least(specific, Severity.HIGH):
            return []
        crashes = _crash_exceptions(ctx)
        jvm = [d for d in ctx.documents if d.kind is DocumentKind.JVM_CRASH]
        if not crashes and not jvm:
            return []
        evidence: list[Evidence] = []
        for doc in ctx.documents:
            if doc.crash_description:
                evidence.append(Evidence(source=doc.path, text=f"Description: {doc.crash_description}"))
        for found in crashes[:2]:
            cause = root_cause(found.chain) or found.exception
            evidence.append(ctx.evidence(found.document, found.entry.line_number + cause.line_index, cause.header()))
        for doc in jvm:
            if doc.entries:
                evidence.append(Evidence(source=doc.path, text=doc.entries[0].message))
        return [
            Diagnosis(
                rule_id=self.rule_id,
                title="The game crashed, but MCA did not recognise the cause",
                severity=Severity.HIGH,
                confidence=Confidence.LOW,
                status=Status.HYPOTHESIS,
                component="Unknown",
                explanation=(
                    "A crash was found, but it does not match any of MCA's known patterns. The evidence "
                    "below shows the crash description and the deepest 'Caused by' exception, which is the "
                    "best starting point."
                ),
                steps=[
                    "Read the deepest 'Caused by' line: it usually names the failing class or resource.",
                    "If you changed mods recently, undo that change and test.",
                    "Otherwise, remove half of the mods (keeping their dependencies), test, and repeat with "
                    "the half that still crashes (binary search).",
                    "Share the full crash report with the modpack or mod author. Consider opening an issue "
                    "for MCA with an anonymised sample so the pattern can be added.",
                ],
                evidence=evidence,
            )
        ]
