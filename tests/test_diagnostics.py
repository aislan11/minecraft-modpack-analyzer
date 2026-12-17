"""Tests for every diagnostic rule: one or more positive cases and a negative case each."""

from __future__ import annotations

from pathlib import Path

from conftest import by_rule, fabric_jar

from modpack_analyzer.analyzer import AnalysisOptions, analyze_path
from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, DiagnosticEngine, Rule
from modpack_analyzer.models import Confidence, Diagnosis, Severity, Status

H = "[10:00:00] [main/{lvl}]: {msg}"


def log(*records: str) -> str:
    return "\n".join(records) + "\n"


def err(msg: str, *extra: str) -> str:
    return "\n".join([H.format(lvl="ERROR", msg=msg), *extra])


def fatal(msg: str, *extra: str) -> str:
    return "\n".join([H.format(lvl="FATAL", msg=msg), *extra])


# --------------------------------------------------------------------------- general


def test_clean_log_has_no_findings(fixtures: Path) -> None:
    result = analyze_path(fixtures / "forge_1201_clean.log")
    assert result.diagnoses == []
    assert result.counts["warnings"] == 2


def test_every_diagnosis_has_required_fields(fixtures: Path) -> None:
    for name in (
        "forge_1201_missing_dep.log",
        "fabric_1201_unmet_deps.log",
        "forge_1122_missing_mods_crash.txt",
        "forge_1201_oom_crash.txt",
        "hs_err_pid4242.log",
        "neoforge_1211_nosuchmethod_crash.txt",
        "fabric_mixin_failure.log",
    ):
        result = analyze_path(fixtures / name)
        assert result.diagnoses, name
        for d in result.diagnoses:
            assert isinstance(d.severity, Severity)
            assert isinstance(d.confidence, Confidence)
            assert isinstance(d.status, Status)
            assert d.component and d.explanation and d.steps, d
            assert d.evidence, d


def test_engine_survives_a_broken_rule() -> None:
    class Broken(Rule):
        rule_id = "test.broken"
        title = "broken"
        summary = "always fails"

        def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
            raise RuntimeError("bug")

    diagnoses, notes = DiagnosticEngine([Broken()]).run(AnalysisContext(documents=[]))
    assert diagnoses == []
    assert "test.broken" in notes[0]


# --------------------------------------------------------------------------- memory


def test_out_of_memory_heap(fixtures: Path) -> None:
    result = analyze_path(fixtures / "forge_1201_oom_crash.txt")
    found = by_rule(result, "memory.out_of_memory")
    assert len(found) == 1
    d = found[0]
    assert d.severity is Severity.CRITICAL and d.status is Status.CONFIRMED
    assert any("2048 MiB" in e.text for e in d.evidence)
    assert result.diagnoses[0].rule_id == "memory.out_of_memory"


def test_out_of_memory_metaspace(analyze_text) -> None:
    result = analyze_text(log(err("Exception", "java.lang.OutOfMemoryError: Metaspace")))
    assert by_rule(result, "memory.out_of_memory")[0].component == "Java Metaspace"


def test_native_memory_failure(fixtures: Path) -> None:
    result = analyze_path(fixtures / "hs_err_native_oom.log")
    d = by_rule(result, "memory.out_of_memory")[0]
    assert d.component == "System memory"
    assert result.environment.allocated_memory_mb == 14 * 1024


def test_no_memory_finding_without_evidence(analyze_text) -> None:
    result = analyze_text(log(err("Could not allocate texture, retrying")))
    assert by_rule(result, "memory.out_of_memory") == []


# --------------------------------------------------------------------------- java


def test_unsupported_class_version(analyze_text) -> None:
    result = analyze_text(
        log(
            fatal(
                "Exception",
                "java.lang.UnsupportedClassVersionError: com/example/fictionmod/Main has been compiled by a more "
                "recent version of the Java Runtime (class file version 65.0), this version of the Java Runtime "
                "only recognizes class file versions up to 61.0",
            )
        )
    )
    d = by_rule(result, "java.version_mismatch")[0]
    assert d.title == "Java 17 is too old: Java 21 or newer is required"
    assert d.status is Status.CONFIRMED


def test_forge_1122_on_java9_plus(analyze_text) -> None:
    result = analyze_text(
        log(
            fatal(
                "Exception",
                "java.lang.ClassCastException: class jdk.internal.loader.ClassLoaders$AppClassLoader cannot be cast to "
                "class java.net.URLClassLoader (jdk.internal.loader.ClassLoaders$AppClassLoader and java.net.URLClassLoader "
                "are in module java.base of loader 'bootstrap')",
            )
        )
    )
    assert "Java 9" in by_rule(result, "java.version_mismatch")[0].title


def test_fabric_java_requirement(fixtures: Path) -> None:
    result = analyze_path(fixtures / "fabric_1201_unmet_deps.log")
    found = by_rule(result, "java.version_mismatch")
    assert found and "21 or later" in found[0].title
    # The java dependency must not be double-reported as a mod dependency problem.
    assert all(d.component != "java" for d in by_rule(result, "deps.version_mismatch"))


def test_environment_java_too_old_is_hypothesis(analyze_text) -> None:
    result = analyze_text(
        log(
            H.format(lvl="INFO", msg="Loading Minecraft 1.20.6 with Fabric Loader 0.15.11"),
            "[10:00:00] [main/INFO] [cpw.mods.modlauncher.Launcher/MODLAUNCHER]: ModLauncher 10 starting: java version 17.0.12 by Eclipse Adoptium; OS Windows 10 arch amd64 version 10.0",
        )
    )
    d = by_rule(result, "java.version_mismatch")[0]
    assert d.status is Status.HYPOTHESIS
    assert "Java 21" in d.title


def test_matching_java_is_not_reported(fixtures: Path) -> None:
    assert by_rule(analyze_path(fixtures / "forge_1201_clean.log"), "java.version_mismatch") == []


# --------------------------------------------------------------------------- dependencies


def test_forge_missing_and_mismatched_dependencies(fixtures: Path) -> None:
    result = analyze_path(fixtures / "forge_1201_missing_dep.log")
    missing = by_rule(result, "deps.missing")
    assert [d.component for d in missing] == ["fictionlib"]
    assert missing[0].related_mods == ["examplemod"]
    mismatch = {d.component: d for d in by_rule(result, "deps.version_mismatch")}
    assert "synthapi" in mismatch
    assert "oldportmod" in mismatch  # requires a different minecraft version
    assert "different minecraft version" in mismatch["oldportmod"].title


def test_fabric_missing_mismatch_and_incompatibility(fixtures: Path) -> None:
    result = analyze_path(fixtures / "fabric_1201_unmet_deps.log")
    assert [d.component for d in by_rule(result, "deps.missing")] == ["synthconfig"]
    titles = [d.title for d in by_rule(result, "deps.version_mismatch")]
    assert any("fabric-api" in t for t in titles)
    assert any("incompatible" in t and "shinyhud" in t for t in titles)


def test_forge_1122_missing_mods(fixtures: Path) -> None:
    result = analyze_path(fixtures / "forge_1122_missing_mods_crash.txt")
    assert sorted(d.component for d in by_rule(result, "deps.missing")) == ["fictionlib", "synthapi"]


def test_forge_requires_wording(analyze_text) -> None:
    result = analyze_text(
        log(err("Mod loading problems:", "\tMod examplemod requires fictionlib 2.1 or above", "\tCurrently, fictionlib is not installed"))
    )
    assert by_rule(result, "deps.missing")[0].component == "fictionlib"


def test_no_dependency_findings_on_clean_log(fixtures: Path) -> None:
    result = analyze_path(fixtures / "forge_1201_clean.log")
    assert by_rule(result, "deps.missing") == [] and by_rule(result, "deps.version_mismatch") == []


# --------------------------------------------------------------------------- duplicates


def test_duplicate_from_forge_log(analyze_text) -> None:
    result = analyze_text(
        log(err("Found duplicate mods:", "\tMod ID: 'jeiaddon' from mod files: jeiaddon-1.0.jar, jeiaddon-1.1.jar"))
    )
    d = by_rule(result, "mods.duplicate")[0]
    assert d.component == "jeiaddon" and d.severity is Severity.CRITICAL


def test_duplicate_from_forge_1122(analyze_text) -> None:
    result = analyze_text(log(err("Found a duplicate mod examplemod at [mods/examplemod-1.0.jar, mods/examplemod-1.1.jar]")))
    assert by_rule(result, "mods.duplicate")[0].component == "examplemod"


def test_duplicate_selected_by_forge_is_medium(analyze_text) -> None:
    result = analyze_text(log(H.format(lvl="WARN", msg="Found 2 mods for first modid examplemod, selecting most recent based on version data")))
    assert by_rule(result, "mods.duplicate")[0].severity is Severity.MEDIUM


def test_duplicate_from_jar_metadata(tmp_path: Path) -> None:
    mods = tmp_path / "mods"
    fabric_jar(mods, "examplemod-1.0.jar", "examplemod", "1.0.0")
    fabric_jar(mods, "examplemod-1.1.jar", "examplemod", "1.1.0")
    fabric_jar(mods, "other-1.0.jar", "othermod", "1.0.0")
    result = analyze_path(tmp_path)
    found = by_rule(result, "mods.duplicate")
    assert [d.component for d in found] == ["examplemod"]
    assert "examplemod-1.0.jar" in found[0].evidence[0].text


def test_no_duplicates_for_distinct_mods(tmp_path: Path) -> None:
    mods = tmp_path / "mods"
    fabric_jar(mods, "a.jar", "moda", "1")
    fabric_jar(mods, "b.jar", "modb", "1")
    assert by_rule(analyze_path(tmp_path), "mods.duplicate") == []


# --------------------------------------------------------------------------- mixin


def test_mixin_failure_attributed_by_loader(fixtures: Path) -> None:
    result = analyze_path(fixtures / "fabric_mixin_failure.log")
    found = by_rule(result, "mixin.apply_failure")
    assert len(found) == 1
    d = found[0]
    assert d.component == "examplemod" and d.confidence is Confidence.HIGH
    assert "net.minecraft.class_310" in d.explanation


def test_mixin_owner_guessed_from_config_is_marked_unverified(analyze_text) -> None:
    result = analyze_text(log(err("Mixin apply failed fictionmod.mixins.json:WorldMixin -> net.minecraft.world.level.Level: boom")))
    d = by_rule(result, "mixin.apply_failure")[0]
    assert d.component == "fictionmod"
    assert d.confidence is Confidence.MEDIUM
    assert "not verified" in d.explanation


def test_mixin_owner_from_jar_metadata(tmp_path: Path) -> None:
    fabric_jar(tmp_path / "mods", "fm.jar", "realid", "1.0", mixins=["oddname.json"])
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "latest.log").write_text(
        log(err("Mixin apply failed oddname.json:WorldMixin -> net.minecraft.world.level.Level: boom")), encoding="utf-8"
    )
    d = by_rule(analyze_path(tmp_path), "mixin.apply_failure")[0]
    assert d.component == "realid" and d.confidence is Confidence.HIGH


def test_mixin_warnings_are_ignored(fixtures: Path) -> None:
    assert by_rule(analyze_path(fixtures / "forge_1201_clean.log"), "mixin.apply_failure") == []


# --------------------------------------------------------------------------- class loading


def test_class_not_found_known_library(analyze_text) -> None:
    result = analyze_text(
        log(
            err(
                "Failed to load",
                "java.lang.ClassNotFoundException: software.bernie.geckolib.animatable.GeoEntity",
                "\tat TRANSFORMER/examplemod@2.0.0/com.example.examplemod.Entities.register(Entities.java:5) ~[examplemod-2.0.0.jar%23190!/:?]",
            )
        )
    )
    d = by_rule(result, "classloading.class_not_found")[0]
    assert d.component == "geckolib"
    assert d.status is Status.HYPOTHESIS
    assert "examplemod" in d.related_mods


def test_no_class_def_found_minecraft_class(analyze_text) -> None:
    result = analyze_text(
        log(
            fatal(
                "Crash",
                "java.lang.NoClassDefFoundError: net/minecraft/client/renderer/OldRenderType",
                "\tat com.example.fictionmod.Render.init(Render.java:3) ~[fictionmod-1.0.jar:?]",
                "Caused by: java.lang.ClassNotFoundException: net.minecraft.client.renderer.OldRenderType",
            )
        )
    )
    found = by_rule(result, "classloading.no_class_def_found")
    assert found and "Minecraft" in found[0].title
    assert found[0].component == "fictionmod-1.0.jar"
    # Explained once by the NoClassDefFoundError rule, not again by ClassNotFoundException.
    assert by_rule(result, "classloading.class_not_found") == []


def test_could_not_initialize_class(analyze_text) -> None:
    result = analyze_text(log(err("x", "java.lang.NoClassDefFoundError: Could not initialize class com.example.fictionmod.Registry")))
    assert "failed to initialise" in by_rule(result, "classloading.no_class_def_found")[0].title


def test_class_not_found_warnings_are_ignored(fixtures: Path) -> None:
    result = analyze_path(fixtures / "forge_1201_clean.log")
    assert by_rule(result, "classloading.class_not_found") == []


def test_no_such_method(fixtures: Path) -> None:
    result = analyze_path(fixtures / "neoforge_1211_nosuchmethod_crash.txt")
    d = by_rule(result, "linkage.no_such_member")[0]
    assert d.component == "fictionaddon"
    assert "getMainHandItemCopy" in d.title
    assert d.status is Status.HYPOTHESIS
    assert any("GuardBehavior" in e.text for e in d.evidence)


def test_no_such_field_old_format(analyze_text) -> None:
    result = analyze_text(log(err("x", "java.lang.NoSuchMethodError: net.minecraft.client.Minecraft.func_71410_x()Lnet/minecraft/client/Minecraft;")))
    d = by_rule(result, "linkage.no_such_member")[0]
    assert "func_71410_x" in d.title and d.confidence is Confidence.LOW


def test_no_linkage_findings_on_clean_log(fixtures: Path) -> None:
    assert by_rule(analyze_path(fixtures / "forge_1201_clean.log"), "linkage.no_such_member") == []


# --------------------------------------------------------------------------- mod loading


def test_fabric_entrypoint_failure(analyze_text) -> None:
    result = analyze_text(
        log(
            fatal(
                "Unreported exception thrown!",
                "java.lang.RuntimeException: Could not execute entrypoint stage 'main' due to errors, provided by 'examplemod' at 'com.example.Main'!",
            )
        )
    )
    d = by_rule(result, "loading.mod_failure")[0]
    assert d.component == "examplemod" and d.status is Status.CONFIRMED


def test_forge_mod_instance_failure(analyze_text) -> None:
    result = analyze_text(log(err("Failed to create mod instance. ModID: brokenmod, class com.example.BrokenMod")))
    assert by_rule(result, "loading.mod_failure")[0].component == "brokenmod"


def test_forge_event_phase_failure(analyze_text) -> None:
    result = analyze_text(
        log(fatal("Crash", "net.minecraftforge.fml.LoadingFailedException: Loading errors encountered: [", "\tExample Mod (examplemod) encountered an error during the common_setup event phase", "]"))
    )
    assert by_rule(result, "loading.mod_failure")[0].component == "examplemod"


def test_forge_1122_mod_crash(analyze_text) -> None:
    result = analyze_text(log(fatal("x", "net.minecraftforge.fml.common.LoaderExceptionModCrash: Caught exception from Example Mod (examplemod)")))
    assert by_rule(result, "loading.mod_failure")[0].component == "examplemod"


def test_no_loading_finding_on_clean_log(fixtures: Path) -> None:
    assert by_rule(analyze_path(fixtures / "forge_1201_clean.log"), "loading.mod_failure") == []


# --------------------------------------------------------------------------- graphics


def test_gpu_driver_native_crash(fixtures: Path) -> None:
    result = analyze_path(fixtures / "hs_err_pid4242.log")
    d = by_rule(result, "graphics.gpu_driver")[0]
    assert d.component == "NVIDIA graphics driver" and d.status is Status.CONFIRMED
    assert result.environment.allocated_memory_mb == 6 * 1024


def test_no_opengl_driver(analyze_text) -> None:
    result = analyze_text(log(err("GLFW error 65542: WGL: The driver does not appear to support OpenGL")))
    assert by_rule(result, "graphics.gpu_driver")[0].title.startswith("No working OpenGL")


def test_shader_compile_failure(analyze_text) -> None:
    result = analyze_text(log(err("Failed to compile shader program composite1")))
    assert by_rule(result, "graphics.rendering")[0].severity is Severity.MEDIUM


def test_rendering_crash_report(analyze_text) -> None:
    text = """---- Minecraft Crash Report ----
Description: Rendering screen

java.lang.NullPointerException: Cannot invoke "Object.toString()" because "label" is null
\tat com.example.fancyui.Widget.draw(Widget.java:40) ~[fancyui-1.0.jar%2399!/:?]
\tat net.minecraft.client.gui.screens.Screen.render(Screen.java:100) ~[client-1.20.1-srg.jar%23233!/:?]

-- System Details --
\tMinecraft Version: 1.20.1
"""
    result = analyze_text(text, name="crash-2026-12-01_10.00.00-client.txt")
    d = by_rule(result, "graphics.rendering")[0]
    assert d.component == "fancyui-1.0.jar"
    assert d.status is Status.HYPOTHESIS


def test_no_graphics_findings_on_clean_log(fixtures: Path) -> None:
    result = analyze_path(fixtures / "forge_1201_clean.log")
    assert by_rule(result, "graphics.gpu_driver") == [] and by_rule(result, "graphics.rendering") == []


# --------------------------------------------------------------------------- datapacks


def test_datapack_fatal_and_parse_errors(analyze_text) -> None:
    result = analyze_text(
        log(
            err("Couldn't parse data file fictionmod:ruby_block from fictionmod:recipes/ruby_block.json"),
            err("Parsing error loading recipe fictionmod:ruby_sword"),
            err("Couldn't load tag forge:ingots/ruby as it is missing following references: fictionmod:ruby"),
            err("Failed to load datapacks, can't proceed with server load"),
        )
    )
    found = by_rule(result, "data.datapack")
    assert {d.severity for d in found} == {Severity.CRITICAL, Severity.MEDIUM}
    parse = next(d for d in found if "data file" in d.title)
    assert parse.component == "fictionmod"


def test_datapack_parse_errors_alone_are_low(analyze_text) -> None:
    result = analyze_text(log(err("Parsing error loading recipe fictionmod:ruby_sword")))
    assert by_rule(result, "data.datapack")[0].severity is Severity.LOW


def test_no_datapack_findings_on_clean_log(fixtures: Path) -> None:
    assert by_rule(analyze_path(fixtures / "forge_1201_clean.log"), "data.datapack") == []


# --------------------------------------------------------------------------- registry


def test_registered_twice(analyze_text) -> None:
    result = analyze_text(log(err("The name fictionmod:ruby has been registered twice, for Block{a} and Block{b}.")))
    d = by_rule(result, "registry.conflict")[0]
    assert d.component == "fictionmod" and d.severity is Severity.CRITICAL


def test_duplicate_key_and_frozen(analyze_text) -> None:
    result = analyze_text(
        log(
            fatal("x", "java.lang.IllegalStateException: Adding duplicate key 'ResourceKey[minecraft:item / fictionmod:gem]' to registry"),
            fatal(
                "y",
                "java.lang.IllegalStateException: Registry is already frozen (trying to add key ResourceKey[minecraft:item / latemod:thing])",
                "\tat com.example.latemod.Items.register(Items.java:9) ~[latemod-1.0.jar:?]",
            ),
        )
    )
    found = by_rule(result, "registry.conflict")
    assert {d.component for d in found} == {"fictionmod", "latemod-1.0.jar"}


def test_registry_object_not_present(analyze_text) -> None:
    result = analyze_text(log(err("x", "java.lang.NullPointerException: Registry Object not present: fictionmod:ruby")))
    assert by_rule(result, "registry.conflict")[0].status is Status.HYPOTHESIS


def test_no_registry_findings_on_clean_log(fixtures: Path) -> None:
    assert by_rule(analyze_path(fixtures / "forge_1201_clean.log"), "registry.conflict") == []


# --------------------------------------------------------------------------- crash-level


def test_stack_trace_suspects_and_loader_suspect(fixtures: Path) -> None:
    result = analyze_path(fixtures / "neoforge_1211_nosuchmethod_crash.txt")
    found = by_rule(result, "crash.stack_trace_suspects")
    components = {d.component for d in found}
    assert "fictionaddon" in components
    assert all(d.status is Status.HYPOTHESIS for d in found)
    assert any("loader suspects" in d.title for d in found)


def test_unclassified_crash_fallback(analyze_text) -> None:
    text = """---- Minecraft Crash Report ----
Description: Ticking block entity

java.lang.IllegalArgumentException: Synthetic failure for tests
\tat net.minecraft.world.level.Level.tickBlockEntities(Level.java:10) ~[client-1.20.1-srg.jar%23233!/:?]

-- System Details --
\tMinecraft Version: 1.20.1
"""
    result = analyze_text(text, name="crash-test.txt")
    d = by_rule(result, "crash.unclassified")[0]
    assert d.confidence is Confidence.LOW and d.status is Status.HYPOTHESIS
    assert any("Ticking block entity" in e.text for e in d.evidence)
    # Only Minecraft frames: nobody is blamed.
    assert by_rule(result, "crash.stack_trace_suspects") == []


def test_fallback_not_used_when_cause_known(fixtures: Path) -> None:
    assert by_rule(analyze_path(fixtures / "forge_1201_oom_crash.txt"), "crash.unclassified") == []


def test_library_mods_are_never_sole_suspect(analyze_text) -> None:
    text = """---- Minecraft Crash Report ----
Description: Unexpected error

java.lang.IllegalStateException: boom
\tat TRANSFORMER/fabric-api@0.92.0/net.fabricmc.fabric.impl.Event.invoke(Event.java:1)
\tat net.minecraft.client.Minecraft.tick(Minecraft.java:1)
"""
    result = analyze_text(text, name="crash-lib.txt")
    assert by_rule(result, "crash.stack_trace_suspects") == []


def test_directory_analysis_finds_everything(tmp_path: Path, fixtures: Path) -> None:
    (tmp_path / "logs").mkdir()
    (tmp_path / "crash-reports").mkdir()
    (tmp_path / "logs" / "latest.log").write_text((fixtures / "fabric_mixin_failure.log").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "crash-reports" / "crash-1.txt").write_text(
        (fixtures / "forge_1201_oom_crash.txt").read_text(encoding="utf-8"), encoding="utf-8"
    )
    fabric_jar(tmp_path / "mods", "examplemod.jar", "examplemod", "1.4.0", mixins=["examplemod.mixins.json"])
    result = analyze_path(tmp_path, AnalysisOptions())
    assert {d.path for d in result.documents} == {"logs/latest.log", "crash-reports/crash-1.txt"}
    rules = {d.rule_id for d in result.diagnoses}
    assert {"memory.out_of_memory", "mixin.apply_failure"} <= rules


def test_expanded_forge_dependencies_match_each_installed_version(fixtures: Path) -> None:
    result = analyze_path(fixtures / "forge_multiple_expanded_deps.log")
    assert {d.component for d in result.diagnoses if d.rule_id == "deps.missing"} == {"firstlib"}
    wrong = {d.component: d.explanation for d in result.diagnoses if d.rule_id == "deps.version_mismatch"}
    assert set(wrong) == {"secondlib", "thirdlib"}
    assert "3.1" in wrong["secondlib"] and "4.2" in wrong["thirdlib"]


def test_watchdog_reports_stall_without_accusing_mod(fixtures: Path) -> None:
    result = analyze_path(fixtures / "server_watchdog_crash.txt")
    [stall] = [d for d in result.diagnoses if d.rule_id == "performance.tick_watchdog"]
    assert stall.status is Status.CONFIRMED
    assert stall.component == "Server tick"
    assert stall.related_mods == []
    assert any("60.00" in ev.text for ev in stall.evidence)
    assert not any(d.rule_id == "crash.unclassified" for d in result.diagnoses)


def test_single_overload_warning_and_parked_worker_are_not_watchdog(tmp_path: Path) -> None:
    path = tmp_path / "latest.log"
    path.write_text(log(
        "[10:00:00] [Server thread/WARN]: Can't keep up! Is the server overloaded? Running 2000ms or 40 ticks behind",
        '[10:00:01] [Worker-Main-1/INFO]: TIMED_WAITING at java.base/jdk.internal.misc.Unsafe.park(Native Method)',
    ), encoding="utf-8")
    assert not any(d.rule_id == "performance.tick_watchdog" for d in analyze_path(path).diagnoses)
