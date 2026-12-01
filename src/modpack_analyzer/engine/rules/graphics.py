"""Rendering problems and GPU / graphics driver failures."""

from __future__ import annotations

import re

from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, Rule, register
from modpack_analyzer.engine.rules._helpers import chain_frames, describe_suspect, strong_suspects, suspects_for
from modpack_analyzer.models import Confidence, Diagnosis, DocumentKind, Evidence, Severity, Status

# Native libraries of graphics drivers, as they appear in hs_err "Problematic frame" lines.
_DRIVER_LIBRARIES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bnvoglv(?:64|32)\.dll\b|libnvidia-glcore\.so|libGLX_nvidia\.so", re.I), "NVIDIA"),
    (re.compile(r"\batio(?:6axx|glxx)\.dll\b|\bamdxc64\.dll\b|amdvlk", re.I), "AMD"),
    (re.compile(r"\big(?:\d{1,2}|xelp|75|4)icd(?:64|32)\.dll\b", re.I), "Intel"),
    (re.compile(r"\b(?:radeonsi|iris|i965|nouveau|swrast|zink)_dri\.so|libgallium", re.I), "Mesa (Linux open-source driver)"),
)
_PROBLEMATIC = re.compile(r"^#\s+(?:C|j|J|V|v)\s+\[(?P<lib>[^+\]]+)")
_NO_DRIVER = re.compile(
    r"Pixel format not accelerated|GDI Generic|Couldn't set pixel format"
    r"|GLFW error (?:65542|65543)|The driver does not appear to support OpenGL"
    r"|WGL: OpenGL profile requested but WGL_ARB_create_context_profile is unavailable"
)
_GL_OOM = re.compile(r"GL_OUT_OF_MEMORY")
_SHADER = re.compile(
    r"(?:Failed to (?:compile|load|link) (?:shader|program)|Shader compilation failed|Could not compile shader"
    r"|Failed to create shader rendering pipeline|\[Shaders\] Error compiling)",
    re.I,
)
_RENDER_DESCRIPTIONS = (
    "Rendering",
    "Tesselating",
    "Tessellating",
    "Batching",
    "Rendering screen",
    "Rendering overlay",
    "Rendering item",
    "Rendering entity",
    "Ticking screen",
)


@register
class GpuDriverRule(Rule):
    """Crashes inside graphics drivers and missing OpenGL support."""

    rule_id = "graphics.gpu_driver"
    title = "Graphics driver problem"
    summary = "Native crashes in GPU driver libraries, missing hardware OpenGL, GLFW driver errors, GL out of memory."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        diagnoses: list[Diagnosis] = []

        for doc in ctx.documents:
            if doc.kind is not DocumentKind.JVM_CRASH:
                continue
            for entry in doc.entries:
                for offset, line in enumerate(entry.extra_lines):
                    frame = _PROBLEMATIC.match(line)
                    if not frame:
                        continue
                    lib = frame.group("lib").strip()
                    vendor = next((v for p, v in _DRIVER_LIBRARIES if p.search(lib)), None)
                    if vendor is None:
                        continue
                    diagnoses.append(
                        Diagnosis(
                            rule_id=self.rule_id,
                            title=f"The game crashed inside the {vendor} graphics driver",
                            severity=Severity.CRITICAL,
                            confidence=Confidence.HIGH,
                            status=Status.CONFIRMED,
                            component=f"{vendor} graphics driver",
                            explanation=(
                                f"The Java virtual machine crashed in native code from {lib}, which is part of "
                                f"the {vendor} graphics driver. This is usually a driver bug or an outdated "
                                "driver, sometimes triggered by a rendering mod or shader pack."
                            ),
                            steps=[
                                f"Update your {vendor} graphics driver from the vendor's official website "
                                "(not only through Windows Update).",
                                "If the crash started after a driver update, try the previous driver version.",
                                "On laptops, make sure Java / the launcher uses the dedicated GPU.",
                                "Temporarily disable shader packs and rendering mods to see if the crash stops.",
                            ],
                            evidence=[ctx.evidence(doc, entry.line_number + offset + 1, line)],
                        )
                    )

        no_driver = ctx.search(_NO_DRIVER, problems_only=False, limit=10)
        if no_driver:
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title="No working OpenGL graphics driver was found",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component="Graphics driver",
                    explanation=(
                        "Minecraft could not get a hardware-accelerated OpenGL context. This happens when "
                        "the graphics driver is missing, very old, or the game runs on a basic display "
                        "adapter ('GDI Generic' / Microsoft Basic Display Adapter)."
                    ),
                    steps=[
                        "Install the official driver for your graphics card from NVIDIA, AMD or Intel.",
                        "On laptops with two GPUs, set Java (javaw.exe) to use the high-performance GPU.",
                        "If you use remote desktop or a virtual machine, run the game locally instead.",
                    ],
                    evidence=[ctx.evidence_for(m) for m in no_driver],
                )
            )

        gl_oom = ctx.search(_GL_OOM, problems_only=True, limit=5)
        if gl_oom:
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title="The graphics card ran out of video memory",
                    severity=Severity.HIGH,
                    confidence=Confidence.MEDIUM,
                    status=Status.CONFIRMED,
                    component="GPU video memory",
                    explanation="OpenGL reported GL_OUT_OF_MEMORY: the GPU could not allocate more video memory.",
                    steps=[
                        "Lower render distance, texture/resource pack resolution and shader quality.",
                        "Close other programs using the GPU.",
                    ],
                    evidence=[ctx.evidence_for(m) for m in gl_oom],
                )
            )
        return diagnoses


@register
class RenderingErrorRule(Rule):
    """Crashes while rendering and shader compilation failures."""

    rule_id = "graphics.rendering"
    title = "Rendering error"
    summary = "Crash reports with rendering descriptions and shader compile/link failures."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        diagnoses: list[Diagnosis] = []
        shader = ctx.search(_SHADER, problems_only=True, limit=10)
        if shader:
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title="A shader failed to compile or load",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.MEDIUM,
                    status=Status.CONFIRMED,
                    component="Shaders / rendering mod",
                    explanation=(
                        "A shader program could not be compiled or loaded. Shader packs and rendering mods "
                        "need specific versions of each other and support from the graphics driver."
                    ),
                    steps=[
                        "Disable the shader pack and test again.",
                        "Update the shader pack and the shader mod (Iris, OptiFine, Oculus...) to versions "
                        "made for each other and for your Minecraft version.",
                        "Update your graphics driver.",
                    ],
                    evidence=[ctx.evidence_for(m) for m in shader],
                )
            )

        for doc in ctx.documents:
            if doc.kind is not DocumentKind.CRASH_REPORT or not doc.crash_description:
                continue
            if not doc.crash_description.startswith(_RENDER_DESCRIPTIONS):
                continue
            exceptions = [f for f in ctx.exceptions() if f.document is doc and not f.exception.is_cause]
            frames = [fr for f in exceptions for fr in chain_frames(f)]
            suspects = strong_suspects(suspects_for(ctx, frames))
            who = (
                f" The stack trace points at {describe_suspect(suspects[0])}."
                if suspects
                else " The stack trace does not clearly point at a mod."
            )
            evidence: list[Evidence] = [ctx.evidence(doc, None, f"Description: {doc.crash_description}")]
            evidence.extend(ctx.evidence_for_exception(f) for f in exceptions[:1])
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"Crash while rendering ({doc.crash_description})",
                    severity=Severity.HIGH,
                    confidence=Confidence.MEDIUM if suspects else Confidence.LOW,
                    status=Status.HYPOTHESIS,
                    component=(suspects[0].mod_id or suspects[0].key) if suspects else "Rendering",
                    explanation=(
                        "The game crashed while drawing something on screen. Common causes are rendering "
                        "mods that conflict, a broken model or texture from a mod or resource pack, or "
                        "graphics driver issues." + who
                    ),
                    steps=[
                        "Remove resource packs and shader packs, then test again.",
                        "Update rendering and optimisation mods (Sodium, Embeddium, Iris, OptiFine...) and "
                        "check they are compatible with each other.",
                        "If a mod is named above, update or temporarily remove it.",
                        "Update your graphics driver.",
                    ],
                    evidence=evidence,
                    related_mods=[s.mod_id or s.key for s in suspects[:1]],
                )
            )
        return diagnoses
