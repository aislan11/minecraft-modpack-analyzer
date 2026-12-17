"""Generate parity cases for the JavaScript engine from the Python engine.

Writes webapp/dist/parity.json: for each case, the input files and the
Python engine's findings as (rule_id, component, severity, status). The Node
script webapp/parity_test.mjs runs the JS engine on the same inputs and
compares. Run both with:  python webapp/parity_cases.py && node webapp/parity_test.mjs
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from modpack_analyzer.analyzer import analyze_path  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
H = "[10:00:00] [main/{lvl}]: {msg}"


def err(msg: str, *extra: str, lvl: str = "ERROR") -> str:
    return "\n".join([H.format(lvl=lvl, msg=msg), *extra]) + "\n"


INLINE = {
    "ordinary_overload": "[10:00:00] [Server thread/WARN]: Can't keep up! Is the server overloaded? Running 2000ms or 40 ticks behind\n"
    "[10:00:01] [Worker-Main-1/INFO]: TIMED_WAITING at java.base/jdk.internal.misc.Unsafe.park(Native Method)\n",
    "watchdog_vanilla": err("A single server tick took 60.00 seconds (should be max 0.05)", lvl="FATAL"),
    "metaspace": err("x", "java.lang.OutOfMemoryError: Metaspace"),
    "direct": err("x", "java.lang.OutOfMemoryError: Direct buffer memory"),
    "ucve": err("x", "java.lang.UnsupportedClassVersionError: com/example/fictionmod/Main has been compiled by a more recent version of the Java Runtime (class file version 65.0), this version of the Java Runtime only recognizes class file versions up to 61.0", lvl="FATAL"),
    "forge112java": err("x", "java.lang.ClassCastException: class jdk.internal.loader.ClassLoaders$AppClassLoader cannot be cast to class java.net.URLClassLoader (x)", lvl="FATAL"),
    "requires": err("Mod loading problems:", "\tMod examplemod requires fictionlib 2.1 or above", "\tCurrently, fictionlib is not installed"),
    "dup": err("Found duplicate mods:", "\tMod ID: 'jeiaddon' from mod files: jeiaddon-1.0.jar, jeiaddon-1.1.jar"),
    "dup112": err("Found a duplicate mod examplemod at [mods/a.jar, mods/b.jar]"),
    "dupsel": err("Found 2 mods for first modid examplemod, selecting most recent based on version data", lvl="WARN"),
    "mixinguess": err("Mixin apply failed fictionmod.mixins.json:WorldMixin -> net.minecraft.world.level.Level: boom"),
    "cnf": err("Failed", "java.lang.ClassNotFoundException: software.bernie.geckolib.animatable.GeoEntity", "\tat TRANSFORMER/examplemod@2.0.0/com.example.examplemod.Entities.register(Entities.java:5) ~[examplemod-2.0.0.jar%23190!/:?]"),
    "ncdf": err("Crash", "java.lang.NoClassDefFoundError: net/minecraft/client/renderer/OldRenderType", "\tat com.example.fictionmod.Render.init(Render.java:3) ~[fictionmod-1.0.jar:?]", "Caused by: java.lang.ClassNotFoundException: net.minecraft.client.renderer.OldRenderType", lvl="FATAL"),
    "initfail": err("x", "java.lang.NoClassDefFoundError: Could not initialize class com.example.fictionmod.Registry"),
    "nsm_old": err("x", "java.lang.NoSuchMethodError: net.minecraft.client.Minecraft.func_71410_x()Lnet/minecraft/client/Minecraft;"),
    "entrypoint": err("Unreported exception thrown!", "java.lang.RuntimeException: Could not execute entrypoint stage 'main' due to errors, provided by 'examplemod' at 'com.example.Main'!", lvl="FATAL"),
    "modinstance": err("Failed to create mod instance. ModID: brokenmod, class com.example.BrokenMod"),
    "phase": err("Crash", "net.minecraftforge.fml.LoadingFailedException: Loading errors encountered: [", "\tExample Mod (examplemod) encountered an error during the common_setup event phase", "]", lvl="FATAL"),
    "glfw": err("GLFW error 65542: WGL: The driver does not appear to support OpenGL"),
    "glooom": err("OpenGL debug message: GL_OUT_OF_MEMORY"),
    "shader": err("Failed to compile shader program composite1"),
    "datapack": err("Couldn't parse data file fictionmod:ruby_block from fictionmod:recipes/ruby_block.json") + err("Parsing error loading recipe fictionmod:ruby_sword") + err("Failed to load datapacks, can't proceed with server load"),
    "worldgen": err("Unknown registry key in ResourceKey[minecraft:root / minecraft:worldgen/biome]: fictionmod:crystal_caves"),
    "regtwice": err("The name fictionmod:ruby has been registered twice, for Block{a} and Block{b}."),
    "frozen": err("y", "java.lang.IllegalStateException: Registry is already frozen (trying to add key ResourceKey[minecraft:item / latemod:thing])", "\tat com.example.latemod.Items.register(Items.java:9) ~[latemod-1.0.jar:?]", lvl="FATAL"),
    "regobj": err("x", "java.lang.NullPointerException: Registry Object not present: fictionmod:ruby"),
    "textures": err("Unable to load model: 'fictionmod:block/ruby_ore' referenced from: fictionmod:ruby_ore#: x", lvl="WARN") + err("Missing textures in model fictionmod:ruby_lamp#lit=true:", lvl="WARN"),
    "stitch": err("x", "net.minecraftforge.fml.common.StitcherException: Unable to fit: bigpack:blocks/dirt - size: 4096x4096"),
    "java_env": H.format(lvl="INFO", msg="Loading Minecraft 1.20.6 with Fabric Loader 0.15.11") + "\n[10:00:00] [main/INFO] [cpw.mods.modlauncher.Launcher/MODLAUNCHER]: ModLauncher 10 starting: java version 17.0.12 by Eclipse Adoptium; OS Windows 10 arch amd64 version 10.0\n",
}

FIXTURE_CASES = [
    "forge_1201_missing_dep.log",
    "forge_multiple_expanded_deps.log",
    "server_watchdog_crash.txt",
    "fabric_1201_unmet_deps.log",
    "forge_1122_missing_mods_crash.txt",
    "forge_1201_oom_crash.txt",
    "hs_err_pid4242.log",
    "hs_err_native_oom.log",
    "neoforge_1211_nosuchmethod_crash.txt",
    "fabric_mixin_failure.log",
    "forge_1201_clean.log",
]


def findings(path: Path) -> list[list[str]]:
    result = analyze_path(path)
    return sorted([d.rule_id, d.component, d.severity.value, d.status.value] for d in result.diagnoses)


def main() -> None:
    cases = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name in FIXTURE_CASES:
            text = (FIX / name).read_text(encoding="utf-8")
            cases[name] = {"files": [{"name": name, "text": text}], "expected": findings(FIX / name)}
        for key, text in INLINE.items():
            target = Path(tmp) / "latest.log"
            target.write_text(text, encoding="utf-8")
            cases[key] = {"files": [{"name": "latest.log", "text": text}], "expected": findings(target)}
    out = ROOT / "webapp" / "dist" / "parity.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(cases)} cases -> {out}")


if __name__ == "__main__":
    main()
