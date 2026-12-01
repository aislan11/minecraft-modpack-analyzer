"""Tests for the streaming latest.log parser and file reading."""

from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from modpack_analyzer.models import DocumentKind, Loader
from modpack_analyzer.parser import parse_document
from modpack_analyzer.parser.latest_log import LogParseLimits, parse_header, parse_log_lines


@pytest.mark.parametrize(
    ("line", "level", "thread", "logger", "message"),
    [
        ("[14:22:01] [main/INFO]: Hello", "INFO", "main", None, "Hello"),
        ("[14:22:01] [Render thread/WARN]: Careful", "WARN", "Render thread", None, "Careful"),
        ("[14:22:01] [main/INFO] (FabricLoader/GameProvider) Loading", "INFO", "main", "FabricLoader/GameProvider", "Loading"),
        ("[14:22:01] [Client thread/ERROR] [FML]: Broken", "ERROR", "Client thread", "FML", "Broken"),
        (
            "[29Nov2026 14:22:01.123] [main/FATAL] [net.minecraftforge.fml.ModLoader/LOADING]: Failed",
            "FATAL",
            "main",
            "net.minecraftforge.fml.ModLoader/LOADING",
            "Failed",
        ),
        ("[14:22:01] [Worker-Main-12/WARNING]: Old style", "WARN", "Worker-Main-12", None, "Old style"),
        ("[14:22:01 ERROR]: Server fork format", "ERROR", None, None, "Server fork format"),
    ],
)
def test_parse_header_formats(line: str, level: str, thread: str | None, logger: str | None, message: str) -> None:
    entry = parse_header(line)
    assert entry is not None
    assert entry.level == level
    assert entry.thread == thread
    assert entry.logger == logger
    assert entry.message == message


def test_non_header_lines_are_not_headers() -> None:
    assert parse_header("\tat net.minecraft.Foo.bar(Foo.java:1)") is None
    assert parse_header("Caused by: java.lang.RuntimeException") is None
    assert parse_header("") is None


def test_continuation_lines_attach_to_previous_entry() -> None:
    lines = [
        "[10:00:00] [main/ERROR]: Something failed",
        "java.lang.IllegalStateException: boom",
        "\tat com.example.Foo.bar(Foo.java:10)",
        "[10:00:01] [main/INFO]: Next",
    ]
    doc = parse_log_lines(lines, "latest.log")
    assert [e.level for e in doc.entries] == ["ERROR", "INFO"]
    assert doc.entries[0].extra_lines[0] == "java.lang.IllegalStateException: boom"
    assert doc.entries[0].line_number == 1
    assert doc.level_counts == {"ERROR": 1, "INFO": 1}


def test_text_before_first_header_is_kept() -> None:
    doc = parse_log_lines(["java.lang.RuntimeException: pasted", "\tat a.b.C.d(C.java:1)"], "paste.log")
    assert doc.entries[0].level is None
    assert doc.entries[0].message.startswith("java.lang.RuntimeException")


def test_forge_environment_detection(fixtures: Path) -> None:
    doc = parse_document(fixtures / "forge_1201_missing_dep.log", "latest.log")
    assert doc is not None
    env = doc.environment
    assert env.minecraft_version == "1.20.1"
    assert env.loader is Loader.FORGE
    assert env.loader_version == "47.3.0"
    assert env.java_version == "17.0.12"
    assert env.java_major == 17
    assert "Windows 10" in (env.operating_system or "")
    assert "TestPlayer" in doc.player_names


def test_fabric_environment_and_mod_list(fixtures: Path) -> None:
    doc = parse_document(fixtures / "fabric_1201_unmet_deps.log", "latest.log")
    assert doc is not None
    assert doc.environment.loader is Loader.FABRIC
    assert doc.environment.loader_version == "0.15.11"
    assert doc.environment.mod_count == 6
    ids = {m.mod_id for m in doc.mods}
    assert {"examplemod", "fabric-api", "shinyhud"} <= ids
    assert "fabric-api-base" not in ids  # nested jar-in-jar entries are not top-level mods


def test_neoforge_detected_from_launch_args() -> None:
    line = "[10:00:00] [main/INFO] [cpw.mods.modlauncher.Launcher/MODLAUNCHER]: ModLauncher running: args [--launchTarget, neoforgeclient, --fml.neoForgeVersion, 21.1.77, --fml.mcVersion, 1.21.1]"
    doc = parse_log_lines([line], "latest.log")
    assert doc.environment.loader is Loader.NEOFORGE
    assert doc.environment.loader_version == "21.1.77"
    assert doc.environment.minecraft_version == "1.21.1"


def test_modlauncher_8_java_line_without_os() -> None:
    line = "[12nov.2026 17:32:33.472] [main/INFO] [cpw.mods.modlauncher.Launcher/MODLAUNCHER]: ModLauncher 8.1.3+8.1.3+main-8.1.x.c94d18ec starting: java version 1.8.0_512 by Temurin"
    env = parse_log_lines([line], "latest.log").environment
    assert (env.java_version, env.java_vendor, env.operating_system) == ("1.8.0_512", "Temurin", None)


def test_forge_1122_environment() -> None:
    lines = [
        "[10:00:00] [main/INFO] [FML]: Forge Mod Loader version 14.23.5.2860 for Minecraft 1.12.2 loading",
        "[10:00:00] [main/INFO] [FML]: Java is Java HotSpot(TM) 64-Bit Server VM, version 1.8.0_421, running on Windows 10:amd64:10.0, installed at C:\\Program Files\\Java",
    ]
    env = parse_log_lines(lines, "latest.log").environment
    assert (env.minecraft_version, env.loader, env.loader_version) == ("1.12.2", Loader.FORGE, "14.23.5.2860")
    assert env.java_major == 8


def test_limits_bound_memory_on_large_logs() -> None:
    def generate():
        for i in range(30_000):
            yield f"[10:00:00] [main/INFO]: info line {i}"
        for i in range(500):
            yield f"[10:00:01] [main/WARN]: warn {i}"
        yield "[10:00:02] [main/ERROR]: big trace"
        for i in range(2_000):
            yield f"\tat com.example.Deep.call{i}(Deep.java:{i})"

    limits = LogParseLimits(max_info_entries=1_000, max_problem_entries=100, max_extra_lines=50)
    doc = parse_log_lines(generate(), "latest.log", limits=limits)
    assert doc.total_lines == 30_000 + 500 + 1 + 2_000
    assert doc.level_counts["INFO"] == 30_000
    assert doc.level_counts["WARN"] == 500
    assert sum(1 for e in doc.entries if e.level == "INFO") == 1_000
    assert sum(1 for e in doc.entries if e.is_problem) == 100
    assert any("not retained" in n for n in doc.notes)


def test_extra_lines_are_capped() -> None:
    lines = ["[10:00:00] [main/ERROR]: trace"] + [f"\tat a.B.c{i}(B.java:1)" for i in range(1000)]
    doc = parse_log_lines(lines, "latest.log", limits=LogParseLimits(max_extra_lines=10))
    assert len(doc.entries[0].extra_lines) == 10
    assert doc.entries[0].extra_truncated == 990


def test_binary_file_is_skipped(tmp_path: Path) -> None:
    target = tmp_path / "latest.log"
    target.write_bytes(b"\x00\x01\x02binary\x00data" * 100)
    assert parse_document(target, "latest.log") is None


def test_malformed_text_does_not_crash(tmp_path: Path) -> None:
    target = tmp_path / "weird.log"
    target.write_bytes("[[[ not a header\n]]] \xff\xfe broken \u00e9\n[10:00] [/]\n\tat\nCaused by:\n".encode("utf-8", "surrogatepass") + b"\xff\xfe\n")
    doc = parse_document(target, "weird.log")
    assert doc is not None
    assert doc.kind is DocumentKind.UNKNOWN
    assert doc.total_lines >= 5


def test_gzip_logs_are_read(tmp_path: Path) -> None:
    target = tmp_path / "2026-11-30-1.log.gz"
    with gzip.open(target, "wt", encoding="utf-8") as handle:
        handle.write("[10:00:00] [main/INFO]: Loading Minecraft 1.20.1 with Fabric Loader 0.15.11\n")
        handle.write("[10:00:01] [main/ERROR]: oops\n")
    doc = parse_document(target, target.name)
    assert doc is not None
    assert doc.environment.loader is Loader.FABRIC
    assert doc.level_counts["ERROR"] == 1


def test_large_file_reads_only_the_tail(tmp_path: Path) -> None:
    target = tmp_path / "latest.log"
    head = "".join(f"[10:00:00] [main/INFO]: filler {i}\n" for i in range(5000))
    target.write_text(head + "[10:00:01] [main/FATAL]: the crash at the end\n", encoding="utf-8")
    doc = parse_document(target, "latest.log", max_bytes=4096)
    assert doc is not None
    assert doc.truncated
    assert any(e.message == "the crash at the end" for e in doc.entries)
    assert doc.total_lines < 5000
