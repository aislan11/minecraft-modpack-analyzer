"""Wording shared by the Markdown, HTML and console outputs."""

from __future__ import annotations

from modpack_analyzer.models import AnalysisResult, Environment, Loader, Status

LOADER_NAMES = {
    Loader.FORGE: "Forge",
    Loader.NEOFORGE: "NeoForge",
    Loader.FABRIC: "Fabric",
    Loader.QUILT: "Quilt",
    Loader.VANILLA: "Vanilla (no mod loader detected)",
    Loader.UNKNOWN: "Unknown",
}

STATUS_TEXT = {
    Status.CONFIRMED: "Confirmed: reported directly by the game, loader or Java",
    Status.HYPOTHESIS: "Hypothesis: inferred by MCA from indirect evidence, may be wrong",
}

DISCLAIMER = (
    "MCA reports what the logs show and labels guesses as hypotheses. A mod listed as "
    "involved is not automatically guilty: always verify by updating or temporarily removing it."
)


def environment_rows(env: Environment) -> list[tuple[str, str]]:
    """``(label, value)`` pairs for the detected environment."""
    loader = LOADER_NAMES[env.loader]
    if env.loader_version and env.loader not in (Loader.UNKNOWN, Loader.VANILLA):
        loader = f"{loader} {env.loader_version}"
    java = env.java_version or "not found"
    if env.java_vendor and env.java_version:
        java = f"{java} ({env.java_vendor})"
    rows = [
        ("Minecraft", env.minecraft_version or "not found"),
        ("Mod loader", loader),
        ("Java", java),
        ("Operating system", env.operating_system or "not found"),
        ("Max memory (-Xmx)", f"{env.allocated_memory_mb} MiB" if env.allocated_memory_mb else "not found"),
        ("Mods", str(env.mod_count) if env.mod_count is not None else "not found"),
    ]
    if env.gpu:
        rows.append(("GPU", env.gpu + (f" (OpenGL {env.opengl_version})" if env.opengl_version else "")))
    return rows


def summary_sentence(result: AnalysisResult) -> str:
    """One-line plain-language summary of the outcome."""
    c = result.counts
    if not result.diagnoses:
        return (
            f"Analysed {c['files']} file(s): {c['fatal']} fatal, {c['errors']} errors, {c['warnings']} warnings. "
            "No known problem pattern was found."
        )
    top = result.diagnoses[0]
    return (
        f"Analysed {c['files']} file(s): {c['fatal']} fatal, {c['errors']} errors, {c['warnings']} warnings. "
        f"{len(result.diagnoses)} finding(s); most important: {top.title}."
    )
