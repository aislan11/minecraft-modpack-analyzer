"""Tests for the crash report parser."""

from __future__ import annotations

from pathlib import Path

from modpack_analyzer.models import DocumentKind, Loader
from modpack_analyzer.parser import parse_document
from modpack_analyzer.parser.crash_report import parse_crash_report_lines


def test_forge_1122_crash_report(fixtures: Path) -> None:
    doc = parse_document(fixtures / "forge_1122_missing_mods_crash.txt", "crash.txt")
    assert doc is not None
    assert doc.kind is DocumentKind.CRASH_REPORT
    assert doc.crash_description and doc.crash_description.startswith("There was a severe problem")
    assert doc.crash_exception[0].startswith("net.minecraftforge.fml.common.MissingModsException")
    env = doc.environment
    assert env.minecraft_version == "1.12.2"
    assert env.loader is Loader.FORGE
    assert env.loader_version == "14.23.5.2860"
    assert env.java_version == "1.8.0_421"
    assert env.java_major == 8
    assert env.allocated_memory_mb == 4096
    assert env.gpu == "NVIDIA GeForce GTX 1660/PCIe/SSE2"
    mods = {m.mod_id: m for m in doc.mods}
    assert mods["examplemod"].version == "1.0.3"
    assert mods["examplemod"].file_name == "examplemod-1.12.2-1.0.3.jar"
    assert mods["examplemod"].load_state == "L"
    assert doc.entries[0].level == "FATAL"


def test_forge_modern_crash_report(fixtures: Path) -> None:
    doc = parse_document(fixtures / "forge_1201_oom_crash.txt", "crash.txt")
    assert doc is not None
    env = doc.environment
    assert (env.minecraft_version, env.loader, env.loader_version) == ("1.20.1", Loader.FORGE, "47.3.0")
    assert env.java_vendor == "Eclipse Adoptium"
    assert env.allocated_memory_mb == 2048
    assert env.gpu == "NVIDIA GeForce GTX 1660"  # "Graphics card #0 name" appears first
    assert env.opengl_version == "4.6.0 NVIDIA 560.94"
    ids = [m.mod_id for m in doc.mods]
    assert ids == ["minecraft", "forge", "examplemod", "bigworldgen"]
    assert doc.suspected_mods_text == "NONE"
    assert env.mod_count == 4


def test_neoforge_crash_report_suspected_mods(fixtures: Path) -> None:
    doc = parse_document(fixtures / "neoforge_1211_nosuchmethod_crash.txt", "crash.txt")
    assert doc is not None
    assert doc.environment.loader is Loader.NEOFORGE
    assert doc.environment.loader_version == "21.1.77"
    assert doc.environment.java_major == 21
    assert doc.suspected_mods_text is not None
    assert doc.suspected_mods_text.splitlines()[0] == "Fiction Addon (fictionaddon), Version: 2.0.0"
    assert "fictionaddon" in {m.mod_id for m in doc.mods}


def test_fabric_crash_report_mod_section() -> None:
    text = """---- Minecraft Crash Report ----
Time: 2026-12-01
Description: Initializing game

java.lang.RuntimeException: Could not execute entrypoint stage 'main' due to errors, provided by 'examplemod' at 'com.example.Main'!
\tat net.fabricmc.loader.impl.FabricLoaderImpl.lambda$invokeEntrypoints$2(FabricLoaderImpl.java:388)

A detailed walkthrough of the error, its code path and all known details is as follows:

-- System Details --
Details:
\tMinecraft Version: 1.20.1
\tJava Version: 17.0.12, Eclipse Adoptium
\tFabric Mods:
\t\texamplemod: Example Mod 1.4.0
\t\tfabric-api: Fabric API 0.92.2+1.20.1
\t\t\tfabric-api-base: Fabric API Base 0.4.31
\t\tfabricloader: Fabric Loader 0.15.11
\tLaunched Version: fabric-loader-0.15.11-1.20.1
"""
    doc = parse_crash_report_lines(text.splitlines(), "crash.txt")
    assert doc.environment.loader is Loader.FABRIC
    mods = {m.mod_id: m for m in doc.mods}
    assert set(mods) == {"examplemod", "fabric-api", "fabricloader"}
    assert mods["fabric-api"].version == "0.92.2+1.20.1"
    assert mods["fabric-api"].name == "Fabric API"
    assert doc.environment.java_major == 17


def test_quilt_table_mod_list() -> None:
    text = """---- Minecraft Crash Report ----
Description: Initializing game

java.lang.IllegalStateException: test

-- System Details --
\tQuilt Mods:
\t\t| Index | Mod          | ID          | Version | Plugin | Flags | File(s)          |
\t\t| ----: | ------------ | ----------- | ------- | ------ | ----- | ---------------- |
\t\t|     0 | Example Mod  | examplemod  | 1.4.0   | quilt  | 0     | examplemod.jar   |
"""
    doc = parse_crash_report_lines(text.splitlines(), "crash.txt")
    assert doc.environment.loader is Loader.QUILT
    assert [(m.mod_id, m.version, m.file_name) for m in doc.mods] == [("examplemod", "1.4.0", "examplemod.jar")]


def test_truncated_crash_report_is_safe() -> None:
    doc = parse_crash_report_lines(["---- Minecraft Crash Report ----", "Description: Unexpected error"], "c.txt")
    assert doc.crash_description == "Unexpected error"
    assert doc.crash_exception == []
    assert doc.entries == []


def test_vanilla_detection() -> None:
    lines = [
        "---- Minecraft Crash Report ----",
        "Description: Ticking entity",
        "",
        "java.lang.NullPointerException: x",
        "",
        "-- System Details --",
        "\tMinecraft Version: 1.21.1",
        "\tIs Modded: Probably not. Client jar signature and brand is untouched",
    ]
    doc = parse_crash_report_lines(lines, "c.txt")
    assert doc.environment.loader is Loader.VANILLA


def test_log_containing_crash_report_is_treated_as_log(tmp_path: Path) -> None:
    target = tmp_path / "latest.log"
    target.write_text(
        "[10:00:00] [Render thread/FATAL]: Crash\n---- Minecraft Crash Report ----\nDescription: x\n",
        encoding="utf-8",
    )
    doc = parse_document(target, "latest.log")
    assert doc is not None
    assert doc.kind is DocumentKind.LATEST_LOG
