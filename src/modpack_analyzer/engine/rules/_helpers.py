"""Shared helpers for rules: known library packages and suspect wording."""

from __future__ import annotations

from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, FoundException
from modpack_analyzer.utils.stacktrace import (
    LIBRARY_MODS,
    Frame,
    Suspect,
    find_suspects,
)

# Java packages that are well known to belong to a specific library mod.
# Only widely used, stable package names are listed. A match is presented to
# the user as "this package normally belongs to ...", never as certainty.
KNOWN_LIBRARY_PACKAGES: tuple[tuple[str, str, str], ...] = (
    ("net.fabricmc.fabric.api.", "fabric-api", "Fabric API"),
    ("net.fabricmc.fabric.impl.", "fabric-api", "Fabric API"),
    ("dev.architectury.", "architectury", "Architectury API"),
    ("me.shedaniel.clothconfig2.", "cloth-config", "Cloth Config API"),
    ("me.shedaniel.autoconfig.", "cloth-config", "Cloth Config API"),
    ("software.bernie.geckolib.", "geckolib", "GeckoLib"),
    ("top.theillusivec4.curios.", "curios", "Curios API"),
    ("dev.emi.trinkets.", "trinkets", "Trinkets"),
    ("mezz.jei.", "jei", "Just Enough Items (JEI)"),
    ("vazkii.patchouli.", "patchouli", "Patchouli"),
    ("com.terraformersmc.modmenu.", "modmenu", "Mod Menu"),
    ("baubles.api.", "baubles", "Baubles"),
    ("net.blay09.mods.balm.", "balm", "Balm"),
    ("fuzs.puzzleslib.", "puzzleslib", "Puzzles Lib"),
    ("dev.isxander.yacl3.", "yet_another_config_lib_v3", "YetAnotherConfigLib"),
    ("mod.azure.azurelib.", "azurelib", "AzureLib"),
    ("com.llamalad7.mixinextras.", "mixinextras", "MixinExtras"),
    ("kotlin.", "kotlin", "a Kotlin language provider (Kotlin for Forge / Fabric Language Kotlin)"),
    ("org.spongepowered.asm.", "mixin", "the Mixin library (MixinBootstrap on Forge 1.12.2)"),
)

PLATFORM_OWNERS: tuple[tuple[str, str], ...] = (
    ("net.minecraft.", "Minecraft"),
    ("com.mojang.", "Minecraft"),
    ("net.minecraftforge.", "Forge"),
    ("net.neoforged.", "NeoForge"),
    ("net.fabricmc.loader.", "Fabric Loader"),
    ("net.fabricmc.api.", "Fabric Loader"),
    ("org.quiltmc.loader.", "Quilt Loader"),
    ("cpw.mods.", "the Forge/NeoForge launcher (ModLauncher)"),
)


def known_library_for(class_name: str) -> tuple[str, str] | None:
    """``(mod_id, display_name)`` if ``class_name`` is in a well-known library package."""
    normalised = class_name.replace("/", ".")
    for prefix, mod_id, display in KNOWN_LIBRARY_PACKAGES:
        if normalised.startswith(prefix):
            return mod_id, display
    return None


def platform_owner(class_name: str) -> str | None:
    """Name of the game/loader component that owns ``class_name``, if any."""
    normalised = class_name.replace("/", ".")
    for prefix, owner in PLATFORM_OWNERS:
        if normalised.startswith(prefix):
            return owner
    return None


def chain_frames(found: FoundException) -> list[Frame]:
    """All frames of an exception chain, outermost exception first."""
    frames: list[Frame] = []
    for exc in found.chain:
        frames.extend(exc.frames)
    return frames


def suspects_for(ctx: AnalysisContext, frames: list[Frame]) -> list[Suspect]:
    """Non-platform components referenced by ``frames``, best first."""
    return find_suspects(frames, ctx.jar_to_mod, ctx.mixin_to_mod)


def strong_suspects(suspects: list[Suspect]) -> list[Suspect]:
    """Suspects identified by module, jar or mixin evidence, minus event-dispatch libraries."""
    return [
        s
        for s in suspects
        if s.kind in ("mod", "jar", "mixin") and (s.mod_id or s.key) not in LIBRARY_MODS
    ]


def describe_suspect(suspect: Suspect) -> str:
    """Human wording for a suspect that states what the evidence actually is."""
    if suspect.kind == "mod":
        return f"mod '{suspect.key}' (named in the stack trace's module path)"
    if suspect.kind == "jar":
        if suspect.mod_id:
            return f"mod '{suspect.mod_id}' (code from {suspect.key})"
        return f"the jar '{suspect.key}'"
    if suspect.kind == "mixin":
        if suspect.mod_id:
            return f"mod '{suspect.mod_id}' (its mixin config {suspect.key} modified a class in the trace)"
        return f"the mixin config '{suspect.key}' (modified a class in the trace)"
    return f"code in the Java package '{suspect.key}' (could not be matched to a specific mod)"


def suspect_label(suspect: Suspect) -> str:
    """Short label for the ``component`` field."""
    return suspect.mod_id or suspect.key


def first_mod_frame(frames: list[Frame]) -> Frame | None:
    """First frame that is not Java, Minecraft or loader code."""
    return next((frame for frame in frames if not frame.is_platform), None)
