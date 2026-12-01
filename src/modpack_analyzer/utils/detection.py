"""Detection helpers: file type, Minecraft environment and Java versions.

All functions here are pure and defensive: they return ``None`` (or leave a
field untouched) when the text does not contain clear evidence. They never
guess a value from indirect hints.
"""

from __future__ import annotations

import re
from pathlib import PurePath

from modpack_analyzer.models import DocumentKind, Environment, Loader

CRASH_REPORT_MARKER = "---- Minecraft Crash Report ----"
JVM_CRASH_MARKER = "A fatal error has been detected by the Java Runtime Environment"

# A typical log4j header: "[14:22:01] [main/INFO] ..." or
# "[29Nov2026 14:22:01.123] [main/INFO] ...".
_LOG_HEADER_RE = re.compile(r"^\[[^\]]{4,40}\]\s+\[[^\]]+/(?:TRACE|DEBUG|INFO|WARN|WARNING|ERROR|FATAL)\]")


def detect_document_kind(file_name: str, head: str) -> DocumentKind:
    """Classify a file from its name and the first few kilobytes of text."""
    name = PurePath(file_name).name.lower()
    first_line = next((line for line in head.splitlines() if line.strip()), "")
    if _LOG_HEADER_RE.match(first_line):
        # A log that merely contains a crash report printed by the loader.
        return DocumentKind.DEBUG_LOG if name.startswith("debug") else DocumentKind.LATEST_LOG
    if CRASH_REPORT_MARKER in head:
        return DocumentKind.CRASH_REPORT
    if JVM_CRASH_MARKER in head or name.startswith("hs_err_pid"):
        return DocumentKind.JVM_CRASH
    if name.startswith("launcher_log"):
        return DocumentKind.LAUNCHER_LOG
    if name.startswith("debug") and name.endswith((".log", ".log.gz")):
        return DocumentKind.DEBUG_LOG
    if name.startswith("latest") and name.endswith(".log"):
        return DocumentKind.LATEST_LOG
    for line in head.splitlines()[:50]:
        if _LOG_HEADER_RE.match(line):
            return DocumentKind.LATEST_LOG
    return DocumentKind.UNKNOWN


def java_major_version(version: str | None) -> int | None:
    """Return the Java feature release for strings like ``1.8.0_382`` or ``17.0.8``."""
    if not version:
        return None
    match = re.match(r"\s*(\d+)(?:\.(\d+))?", version)
    if not match:
        return None
    first = int(match.group(1))
    if first == 1 and match.group(2):
        return int(match.group(2))
    return first


def class_file_to_java(class_version: float) -> int | None:
    """Map a class-file major version (52.0, 61.0...) to the Java release.

    Class-file major version N corresponds to Java N - 44 for Java 5 and newer.
    """
    major = int(class_version)
    if major < 49:
        return None
    return major - 44


def parse_minecraft_version(version: str | None) -> tuple[int, int, int] | None:
    """Parse ``1.20.1`` style versions. Returns ``None`` for snapshots/unknown formats."""
    if not version:
        return None
    match = re.fullmatch(r"1\.(\d+)(?:\.(\d+))?", version.strip())
    if not match:
        return None
    return (1, int(match.group(1)), int(match.group(2) or 0))


def required_java_for_minecraft(version: str | None) -> int | None:
    """Minimum Java release required by a Minecraft release, when known.

    Only covers release lines MCA has verified data for (1.12 to 1.21.x).
    Returns ``None`` for other versions instead of guessing.
    """
    parsed = parse_minecraft_version(version)
    if parsed is None:
        return None
    _, minor, patch = parsed
    if 12 <= minor <= 16:
        return 8
    if minor == 17:
        return 16
    if minor in (18, 19) or (minor == 20 and patch <= 4):
        return 17
    if (minor == 20 and patch >= 5) or minor == 21:
        return 21
    return None


def parse_memory_flag(text: str) -> int | None:
    """Return the ``-Xmx`` value in MiB from a JVM argument string."""
    match = re.search(r"-Xmx(\d+)([kKmMgGtT]?)\b", text)
    if not match:
        return None
    amount = int(match.group(1))
    unit = match.group(2).lower()
    factor = {"": 1 / (1024 * 1024), "k": 1 / 1024, "m": 1, "g": 1024, "t": 1024 * 1024}[unit]
    return int(amount * factor)


_ENV_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"Loading Minecraft (?P<mc>\S+) with Fabric Loader (?P<lv>\S+)"), "fabric"),
    (re.compile(r"Loading Minecraft (?P<mc>\S+) with Quilt Loader (?P<lv>\S+)"), "quilt"),
    (re.compile(r"NeoForge mod loading, version (?P<lv>[^,\s]+), for MC (?P<mc>[^\s,]+)"), "neoforge"),
    (re.compile(r"(?<!Neo)Forge mod loading, version (?P<lv>[^,\s]+), for MC (?P<mc>[^\s,]+)"), "forge"),
    (re.compile(r"Forge Mod Loader version (?P<lv>\S+) for Minecraft (?P<mc>\S+)"), "forge"),
    (re.compile(r"MinecraftForge v(?P<lv>[\d.]+) Initialized"), "forge"),
]

_FML_ARGS_MC = re.compile(r"--fml\.mcVersion,\s*(?P<mc>[\w.\-]+)")
_FML_ARGS_FORGE = re.compile(r"--fml\.forgeVersion,\s*(?P<lv>[\w.\-]+)")
_FML_ARGS_NEO = re.compile(r"--fml\.neoForgeVersion,\s*(?P<lv>[\w.\-]+)")
_LAUNCH_TARGET = re.compile(r"--launchTarget,\s*(?P<t>[\w]+)")
_JAVA_IS = re.compile(r"Java is (?P<vm>.+?), version (?P<v>[\w.\-+]+), running on (?P<os>[^,]+)")
_MODLAUNCHER_JAVA = re.compile(
    r"java version (?P<v>[\w.\-+]+) by (?P<vendor>[^;\r\n]+?)"
    r"(?:; OS (?P<os>.+?) arch (?P<arch>\S+) version (?P<osv>\S+))?\s*$"
)
_CRASH_KV = re.compile(r"^\s*(?P<key>[A-Za-z][A-Za-z0-9 #()/.\-]{1,60}):\s*(?P<value>.*)$")
_PLAYER_PATTERNS = [
    re.compile(r"Setting user: (?P<name>[A-Za-z0-9_]{2,16})\b"),
    re.compile(r"--username[,=\s]+(?P<name>[A-Za-z0-9_]{2,16})\b"),
]


def detect_player_names(text: str) -> set[str]:
    """Player names that appear in "Setting user" lines or launcher arguments.

    The names are only used to redact them from reports.
    """
    names: set[str] = set()
    for pattern in _PLAYER_PATTERNS:
        for match in pattern.finditer(text):
            names.add(match.group("name"))
    return names


def _set(env: Environment, name: str, value: object, source: str) -> None:
    if value is None or value == "":
        return
    if name == "loader":
        if env.loader is Loader.UNKNOWN:
            env.loader = value  # type: ignore[assignment]
            env.sources["loader"] = source
        return
    if getattr(env, name) is None:
        setattr(env, name, value)
        env.sources[name] = source


def update_environment_from_line(env: Environment, line: str, source: str) -> None:
    """Fill environment fields from one log line when it contains clear evidence."""
    if "Minecraft" in line or "Forge" in line or "Quilt" in line:
        for pattern, loader in _ENV_PATTERNS:
            match = pattern.search(line)
            if match:
                _set(env, "loader", Loader(loader), source)
                groups = match.groupdict()
                if groups.get("mc"):
                    _set(env, "minecraft_version", groups["mc"], source)
                if groups.get("lv"):
                    _set(env, "loader_version", groups["lv"], source)
                break
    if "--fml." in line or "--launchTarget" in line:
        neo = _FML_ARGS_NEO.search(line)
        target = _LAUNCH_TARGET.search(line)
        if neo:
            _set(env, "loader", Loader.NEOFORGE, source)
            _set(env, "loader_version", neo.group("lv"), source)
        elif target and target.group("t").startswith("neoforge"):
            _set(env, "loader", Loader.NEOFORGE, source)
        else:
            forge = _FML_ARGS_FORGE.search(line)
            if forge:
                _set(env, "loader", Loader.FORGE, source)
                _set(env, "loader_version", forge.group("lv"), source)
            elif target and ("forge" in target.group("t") or target.group("t").startswith("fml")):
                _set(env, "loader", Loader.FORGE, source)
        mc = _FML_ARGS_MC.search(line)
        if mc:
            _set(env, "minecraft_version", mc.group("mc"), source)
    if "Java is " in line:
        match = _JAVA_IS.search(line)
        if match:
            _set(env, "java_version", match.group("v"), source)
            _set(env, "operating_system", match.group("os").strip(), source)
    if "java version" in line:
        match = _MODLAUNCHER_JAVA.search(line)
        if match:
            _set(env, "java_version", match.group("v"), source)
            _set(env, "java_vendor", match.group("vendor").strip(), source)
            if match.group("os"):
                _set(env, "operating_system", f"{match.group('os')} {match.group('osv')} ({match.group('arch')})", source)
    if "-Xmx" in line:
        _set(env, "allocated_memory_mb", parse_memory_flag(line), source)


def update_environment_from_crash_header(env: Environment, line: str, source: str) -> None:
    """Fill environment fields from ``Key: value`` lines of a crash report."""
    match = _CRASH_KV.match(line)
    if not match:
        return
    key = match.group("key").strip()
    value = match.group("value").strip()
    if not value:
        return
    if key == "Minecraft Version":
        _set(env, "minecraft_version", value, source)
    elif key == "Java Version":
        version, _, vendor = value.partition(",")
        _set(env, "java_version", version.strip(), source)
        _set(env, "java_vendor", vendor.strip() or None, source)
    elif key == "Operating System":
        _set(env, "operating_system", value, source)
    elif key == "JVM Flags":
        _set(env, "allocated_memory_mb", parse_memory_flag(value), source)
    elif key in ("Graphics card #0 name", "GPU"):
        _set(env, "gpu", value, source)
    elif key == "Backend API":
        renderer, sep, rest = value.partition(" GL version ")
        if sep:
            _set(env, "gpu", renderer.strip(), source)
            _set(env, "opengl_version", rest.split(",")[0].strip(), source)
    elif key == "GL info":
        renderer = re.search(r"Renderer: '([^']+)'", value)
        version = re.search(r"Version: '([^']+)'", value)
        if renderer:
            _set(env, "gpu", renderer.group(1), source)
        if version:
            _set(env, "opengl_version", version.group(1), source)
    elif key == "FML":
        forge = re.search(r"Powered by Forge ([\w.\-]+)", value)
        _set(env, "loader", Loader.FORGE, source)
        if forge:
            _set(env, "loader_version", forge.group(1), source)
    elif key == "Forge":
        # 1.13+ style: "Forge: net.minecraftforge:47.2.0"
        version = value.rsplit(":", 1)[-1].strip()
        _set(env, "loader", Loader.FORGE, source)
        _set(env, "loader_version", version, source)
    elif key in ("NeoForge", "NeoForge Version"):
        _set(env, "loader", Loader.NEOFORGE, source)
        _set(env, "loader_version", value.rsplit(":", 1)[-1].strip(), source)
    else:
        update_environment_from_line(env, line, source)
