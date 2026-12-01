"""Memory-related failures: Java heap, metaspace, direct and native memory."""

from __future__ import annotations

import re

from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, Rule, register
from modpack_analyzer.models import Confidence, Diagnosis, Evidence, Severity, Status

_OOM = re.compile(r"java\.lang\.OutOfMemoryError(?::\s*(?P<kind>[^\r\n]+))?")
_NATIVE = re.compile(
    r"There is insufficient memory for the Java Runtime Environment to continue"
    r"|Native memory allocation \((?:malloc|mmap)\) failed"
)
_GAME_OOM = re.compile(r"Minecraft has run out of memory|^\s*Out of memory!?\s*$")

_STEPS_HEAP = [
    "Increase the maximum memory given to the game in your launcher (the -Xmx setting). "
    "Large modpacks commonly need 6-8 GB; small ones 3-4 GB.",
    "Do not allocate more than roughly half to two thirds of your computer's RAM: the "
    "operating system, the graphics driver and Java itself need memory too.",
    "If the error persists with enough memory, a mod may be leaking memory. Try removing "
    "recently added mods, or test with a smaller render distance.",
    "Check whether the crash happens in one specific place (a dimension, a large build): "
    "that can point to the mod or structure responsible.",
]
_STEPS_METASPACE = [
    "Metaspace holds loaded Java classes; very large modpacks can exhaust it.",
    "Remove any -XX:MaxMetaspaceSize limit from your JVM arguments, or raise it.",
    "Make sure you use a 64-bit Java installation.",
]
_STEPS_DIRECT = [
    "Direct buffer memory is used for graphics and networking data outside the Java heap.",
    "Remove or raise any -XX:MaxDirectMemorySize limit in your JVM arguments.",
    "Lower render distance, resource pack resolution or shader settings, then test again.",
]
_STEPS_NATIVE = [
    "The operating system refused to give Java more memory. Close other programs and try again.",
    "Make sure you use a 64-bit Java installation (32-bit Java is limited to about 1.5 GB).",
    "Lower the -Xmx value if it is close to or above your free RAM.",
    "On Windows, make sure the page file (virtual memory) is enabled and not too small.",
]
_STEPS_THREADS = [
    "Java could not create a new thread. This is usually an operating-system limit or a "
    "mod creating threads without limit.",
    "Close other programs, then check if a mod is known to create many threads (look at "
    "thread names in the log near the error).",
]


def _memory_evidence(ctx: AnalysisContext) -> list[Evidence]:
    env = ctx.environment
    if env.allocated_memory_mb is None:
        return []
    source = env.sources.get("allocated_memory_mb", "environment")
    return [
        Evidence(
            source=source,
            text=f"Maximum Java heap configured with -Xmx: {env.allocated_memory_mb} MiB",
        )
    ]


@register
class OutOfMemoryRule(Rule):
    """Detects ``OutOfMemoryError`` and native memory exhaustion."""

    rule_id = "memory.out_of_memory"
    title = "The game ran out of memory"
    summary = "OutOfMemoryError (heap, GC overhead, metaspace, direct buffers, threads) and native allocation failures."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        diagnoses: list[Diagnosis] = []
        by_kind: dict[str, list[Evidence]] = {}
        for match in ctx.search(_OOM, problems_only=False):
            kind = (match.match.group("kind") or "").strip()
            by_kind.setdefault(kind, []).append(ctx.evidence_for(match))
        for match in ctx.search(_GAME_OOM, problems_only=False):
            by_kind.setdefault("Java heap space", []).append(ctx.evidence_for(match))

        for kind, evidence in by_kind.items():
            lowered = kind.lower()
            if "metaspace" in lowered:
                title, steps, component = "Java ran out of Metaspace (class memory)", _STEPS_METASPACE, "Java Metaspace"
                explanation = (
                    "Java ran out of the memory area that stores loaded classes. This happens with very "
                    "large modpacks or when a JVM argument limits Metaspace."
                )
            elif "direct buffer" in lowered:
                title, steps, component = "Java ran out of direct buffer memory", _STEPS_DIRECT, "Java direct memory"
                explanation = (
                    "Java ran out of off-heap memory used for graphics and network buffers. A memory "
                    "limit flag, very high graphics settings or a rendering mod can cause this."
                )
            elif "native thread" in lowered:
                title, steps, component = "Java could not create a new thread", _STEPS_THREADS, "Operating system / threads"
                explanation = "The JVM reported it could not start another thread, so the game stopped."
            else:
                title, steps, component = self.title, _STEPS_HEAP, "Java heap memory"
                detail = f" ({kind})" if kind else ""
                explanation = (
                    f"Java reported an OutOfMemoryError{detail}. The game needed more memory than the "
                    "maximum it was allowed to use, so it crashed or froze."
                )
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=title,
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component=component,
                    explanation=explanation,
                    steps=list(steps),
                    evidence=evidence + _memory_evidence(ctx),
                )
            )

        native = ctx.search(_NATIVE, problems_only=False)
        if native:
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title="The computer ran out of memory for Java (native allocation failed)",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component="System memory",
                    explanation=(
                        "The Java virtual machine itself could not get memory from the operating system. "
                        "This is different from a full Java heap: the whole computer (RAM plus page file) "
                        "did not have enough free memory, or Java is 32-bit."
                    ),
                    steps=list(_STEPS_NATIVE),
                    evidence=[ctx.evidence_for(m) for m in native] + _memory_evidence(ctx),
                )
            )
        return diagnoses
