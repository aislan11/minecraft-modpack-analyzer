"""Extra coverage added during the pre-release review.

* privacy on Windows, Linux and macOS path styles and JVM environment dumps;
* Java detection for ModLauncher 8, Fabric mod lists and old Minecraft versions;
* rule branches that the first test pass did not exercise.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import by_rule

from modpack_analyzer.models import Confidence, Severity, Status
from modpack_analyzer.parser import parse_document
from modpack_analyzer.parser.crash_report import parse_crash_report_lines
from modpack_analyzer.parser.latest_log import parse_log_lines
from modpack_analyzer.utils.privacy import Redactor

H = "[10:00:00] [main/{lvl}]: {msg}"


def log(*records: str) -> str:
    return "\n".join(records) + "\n"


def err(msg: str, *extra: str) -> str:
    return "\n".join([H.format(lvl="ERROR", msg=msg), *extra])


# ------------------------------------------------------------------ privacy


@pytest.mark.parametrize(
    "text",
    [
        r"C:\Users\alice\AppData\Roaming\.minecraft\mods",  # Windows
        r"c:\users\alice\curseforge",  # Windows, lower case
        "C:/Users/alice/AppData/Roaming/.minecraft",  # Windows, Java-style slashes
        r"C:\\Users\\alice\\AppData",  # Windows, escaped in JSON / hs_err
        r"C:\Documents and Settings\alice\Application Data",  # old Windows
        r"D:\Users\alice\Games",  # other drive
        "file:///C:/Users/alice/.minecraft/logs",  # URI
        "/home/alice/.minecraft/logs/latest.log",  # Linux
        "/home/alice/.var/app/org.prismlauncher.PrismLauncher/data",  # Linux Flatpak
        "/var/home/alice/.minecraft",  # Fedora Silverblue
        "/Users/alice/Library/Application Support/minecraft",  # macOS
        "USERNAME=alice",  # hs_err environment (Windows)
        "USER=alice",  # hs_err environment (Linux/macOS)
        "LOGNAME=alice",
        "-Duser.name=alice",
    ],
)
def test_user_name_redacted_on_every_os(text: str) -> None:
    out = Redactor().redact(text)
    assert "alice" not in out, out
    assert "<user>" in out


def test_user_name_with_spaces_on_windows() -> None:
    out = Redactor().redact(r"C:\Users\Alice Smith\AppData\Roaming\.minecraft")
    assert "Alice" not in out and "Smith" not in out


def test_redaction_keeps_useful_text() -> None:
    text = "net.minecraft.world.level.Level.tick(Level.java:479) /home/ version 1.20.1 /Users/"
    assert Redactor().redact(text) == text


def test_hs_err_environment_is_redacted_in_report(tmp_path: Path, fixtures: Path) -> None:
    from modpack_analyzer.analyzer import analyze_path
    from modpack_analyzer.reports import render_json

    target = tmp_path / "hs_err_pid1.log"
    target.write_text(
        (fixtures / "hs_err_pid4242.log").read_text(encoding="utf-8")
        + "\nEnvironment Variables:\nUSERNAME=alice\nHOME=/home/alice\n",
        encoding="utf-8",
    )
    text = render_json(analyze_path(target))
    assert "alice" not in text and "TestPlayer" not in text


# ------------------------------------------------------------------ HTML safety


def test_html_has_no_scripts_or_external_resources(fixtures: Path) -> None:
    from modpack_analyzer.analyzer import analyze_path
    from modpack_analyzer.reports import render_html

    html = render_html(analyze_path(fixtures / "neoforge_1211_nosuchmethod_crash.txt")).lower()
    # URLs may appear as escaped *text* (e.g. an issue tracker in evidence), never as resources or links.
    for forbidden in ("<script", "url(", "@import", "<link", "<img", "<iframe", "src=", 'href="http', "href='http"):
        assert forbidden not in html, forbidden
    assert 'name="sevfilter"' in html and "critical only (0)" in html


def test_html_escapes_attribute_and_tag_injection(analyze_text) -> None:
    from modpack_analyzer.reports import render_html

    payload = '"><img src=x onerror=alert(1)>'
    html = render_html(analyze_text(err(f"Parsing error loading recipe evil:{payload}") + "\n"))
    assert "<img" not in html and "onerror=alert(1)>" not in html


# ------------------------------------------------------------------ Java detection


def test_java_from_fabric_mod_list(fixtures: Path) -> None:
    doc = parse_document(fixtures / "fabric_mixin_failure.log", "latest.log")
    assert doc is not None and doc.environment.java_major == 17


def test_java_from_fabric_crash_report_mod_list() -> None:
    lines = [
        "---- Minecraft Crash Report ----",
        "Description: Initializing game",
        "",
        "java.lang.IllegalStateException: x",
        "",
        "-- System Details --",
        "\tFabric Mods: ",
        "\t\tjava: OpenJDK 64-Bit Server VM 21",
        "\t\tminecraft: Minecraft 1.21.1",
    ]
    assert parse_crash_report_lines(lines, "c.txt").environment.java_major == 21


@pytest.mark.parametrize(
    ("line", "version", "vendor"),
    [
        # ModLauncher 8 (Forge 1.16.5): no OS part.
        ("ModLauncher 8.1.3+8.1.3+main-8.1.x.c94d18ec starting: java version 1.8.0_512 by Temurin", "1.8.0_512", "Temurin"),
        ("ModLauncher 8.0.9+86+master.3cf110c starting: java version 11.0.25 by Eclipse Adoptium", "11.0.25", "Eclipse Adoptium"),
        # ModLauncher 9/10 (Forge 1.17+).
        ("ModLauncher 10.0.9 starting: java version 17.0.12 by Eclipse Adoptium; OS Linux arch amd64 version 6.8.0", "17.0.12", "Eclipse Adoptium"),
    ],
)
def test_modlauncher_java_lines(line: str, version: str, vendor: str) -> None:
    env = parse_log_lines([f"[10:00:00] [main/INFO] [cpw.mods.modlauncher.Launcher/MODLAUNCHER]: {line}"], "l").environment
    assert (env.java_version, env.java_vendor) == (version, vendor)


def test_jvm_crash_log_java_8_version(tmp_path: Path) -> None:
    target = tmp_path / "hs_err_pid9.log"
    target.write_text(
        "#\n# A fatal error has been detected by the Java Runtime Environment:\n#\n"
        "# JRE version: Java(TM) SE Runtime Environment (8.0_421-b09) (build 1.8.0_421-b09)\n",
        encoding="utf-8",
    )
    doc = parse_document(target, target.name)
    assert doc is not None and doc.environment.java_major == 8


def test_forge_1122_environment_on_java_17_is_hypothesis(analyze_text) -> None:
    result = analyze_text(
        log(
            "[10:00:00] [main/INFO] [FML]: Forge Mod Loader version 14.23.5.2860 for Minecraft 1.12.2 loading",
            "[10:00:00] [main/INFO] [FML]: Java is OpenJDK 64-Bit Server VM, version 17.0.12, running on Windows 10:amd64:10.0, installed at C:\\Java",
        )
    )
    d = by_rule(result, "java.version_mismatch")[0]
    assert d.status is Status.HYPOTHESIS and d.severity is Severity.MEDIUM


def test_old_unsupported_major_minor(analyze_text) -> None:
    result = analyze_text(log(err("x", "java.lang.UnsupportedClassVersionError: com/example/Foo : Unsupported major.minor version 52.0")))
    assert "Java 8" in by_rule(result, "java.version_mismatch")[0].title


# ------------------------------------------------------------------ input discovery


def test_plain_folder_reads_all_loose_logs_not_only_hs_err(tmp_path: Path, fixtures: Path) -> None:
    from modpack_analyzer.analyzer import analyze_path

    for name in ("hs_err_pid4242.log", "fabric_mixin_failure.log", "forge_1201_oom_crash.txt"):
        (tmp_path / name).write_text((fixtures / name).read_text(encoding="utf-8"), encoding="utf-8")
    result = analyze_path(tmp_path)
    assert {d.path for d in result.documents} == {"hs_err_pid4242.log", "fabric_mixin_failure.log", "forge_1201_oom_crash.txt"}
    rules = {d.rule_id for d in result.diagnoses}
    assert {"graphics.gpu_driver", "mixin.apply_failure", "memory.out_of_memory"} <= rules


# ------------------------------------------------------------------ textures / models


def test_missing_textures_grouped_by_namespace(analyze_text) -> None:
    result = analyze_text(
        log(
            H.format(lvl="WARN", msg="Unable to load model: 'minecraft:fictionmod' referenced from: fictionmod:ruby_ore#facing=north: x"),
            H.format(lvl="WARN", msg="Missing textures in model fictionmod:ruby_lamp#lit=true:"),
            H.format(lvl="WARN", msg="Using missing texture, unable to load shinypack:textures/blocks/stone.png"),
        )
    )
    d = by_rule(result, "resources.missing_assets")[0]
    assert d.component == "fictionmod" and d.severity is Severity.LOW and "3 texture" in d.title


def test_texture_atlas_stitching_failure(analyze_text) -> None:
    result = analyze_text(
        log(err("x", "net.minecraftforge.fml.common.StitcherException: Unable to fit: bigpack:blocks/dirt - size: 4096x4096 - Maybe try a lowerresolution resourcepack?"))
    )
    d = by_rule(result, "resources.missing_assets")[0]
    assert d.severity is Severity.CRITICAL and d.component == "bigpack"


def test_no_texture_findings_on_clean_log(fixtures: Path) -> None:
    from modpack_analyzer.analyzer import analyze_path

    assert by_rule(analyze_path(fixtures / "forge_1201_clean.log"), "resources.missing_assets") == []


# ------------------------------------------------------------------ rule branches


@pytest.mark.parametrize(
    ("kind", "component"),
    [
        ("Direct buffer memory", "Java direct memory"),
        ("unable to create native thread: possibly out of memory or process/resource limits reached", "Operating system / threads"),
        ("GC overhead limit exceeded", "Java heap memory"),
    ],
)
def test_out_of_memory_kinds(analyze_text, kind: str, component: str) -> None:
    result = analyze_text(log(err("x", f"java.lang.OutOfMemoryError: {kind}")))
    assert by_rule(result, "memory.out_of_memory")[0].component == component


def test_gl_out_of_memory(analyze_text) -> None:
    result = analyze_text(log(err("OpenGL debug message: GL_OUT_OF_MEMORY")))
    assert by_rule(result, "graphics.gpu_driver")[0].component == "GPU video memory"


def test_mixin_transformer_error_without_apply_line(analyze_text) -> None:
    result = analyze_text(
        log(err("x", "org.spongepowered.asm.mixin.transformer.throwables.MixinTransformerError: An unexpected critical error was encountered", "Caused by: ... in config [fictionmod.mixins.json] FAILED during APPLY"))
    )
    d = by_rule(result, "mixin.apply_failure")[0]
    assert d.component == "fictionmod" and d.confidence is Confidence.MEDIUM


def test_duplicate_generic_exception(analyze_text) -> None:
    result = analyze_text(log(err("x", "net.minecraftforge.fml.common.DuplicateModsFoundException")))
    assert by_rule(result, "mods.duplicate")[0].component == "mods folder"


def test_class_not_found_unknown_library(analyze_text) -> None:
    result = analyze_text(log(err("x", "java.lang.ClassNotFoundException: org.example.unknownlib.Helper")))
    d = by_rule(result, "classloading.class_not_found")[0]
    assert d.title == "Missing class: org.example.unknownlib.Helper"
    assert d.confidence is Confidence.LOW


def test_no_class_def_found_not_on_clean_log(fixtures: Path) -> None:
    from modpack_analyzer.analyzer import analyze_path

    assert by_rule(analyze_path(fixtures / "forge_1201_clean.log"), "classloading.no_class_def_found") == []


@pytest.mark.parametrize(
    "line",
    [
        "Caught exception during event FMLCommonSetupEvent dispatch for modid examplemod",
        "Example Mod (examplemod) has failed to load correctly",
    ],
)
def test_more_mod_loading_messages(analyze_text, line: str) -> None:
    assert by_rule(analyze_text(log(err(line))), "loading.mod_failure")[0].component == "examplemod"


def test_unknown_worldgen_registry_key(analyze_text) -> None:
    result = analyze_text(log(err("Unknown registry key in ResourceKey[minecraft:root / minecraft:worldgen/biome]: fictionmod:crystal_caves")))
    d = by_rule(result, "data.datapack")[0]
    assert d.component == "fictionmod" and d.severity is Severity.HIGH


def test_unidentified_registry_mapping(analyze_text) -> None:
    result = analyze_text(log(err("Unidentified mapping from registry minecraft:block")))
    assert by_rule(result, "registry.conflict")[0].component == "World save"
