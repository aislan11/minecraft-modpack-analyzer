"""Java stack-trace parsing and attribution of frames to mods.

Attribution only uses evidence printed in the trace itself:

* the jar a frame came from (``~[examplemod-1.2.jar%23123!/:?]``);
* the module layer name (``TRANSFORMER/examplemod@1.2/...``);
* mixin configs that transformed a class (``pl:mixin:APP:examplemod.mixins.json:...``).

A Java package name alone (``com.example.foo``) is reported as a package, not
as a mod ID, because package names do not reliably map to mod IDs.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

_FRAME_RE = re.compile(
    r"^\s*at\s+(?P<target>[^\s(]+)\((?P<loc>[^)]*)\)"
    r"(?:\s*~?\[(?P<jar>[^\]]*)\])?"
    r"(?:\s*\{(?P<transformers>[^}]*)\})?"
)
_EXCEPTION_RE = re.compile(
    r"^\s*(?:Exception in thread \"[^\"]*\"\s+)?(?P<caused>Caused by:\s+|Suppressed:\s+)?"
    r"(?P<type>(?:[a-zA-Z_$][\w$]*\.)+[A-Z][\w$]*(?:Exception|Error|Throwable|Failure))"
    r"(?::\s?(?P<msg>.*))?$"
)
_MIXIN_IN_TRANSFORMERS = re.compile(r"pl:mixin:APP:(?P<cfg>[\w.\-]+\.json)")
_MODULE_RE = re.compile(r"^(?P<mod>[a-z][a-z0-9_\-]{1,63})@(?P<ver>[^/]+)$")

PLATFORM_PACKAGES: tuple[str, ...] = (
    "java.",
    "javax.",
    "jdk.",
    "sun.",
    "com.sun.",
    "net.minecraft.",
    "com.mojang.",
    "net.minecraftforge.",
    "net.neoforged.",
    "net.fabricmc.",
    "org.quiltmc.",
    "cpw.mods.",
    "org.spongepowered.",
    "com.google.",
    "org.apache.",
    "io.netty.",
    "it.unimi.",
    "org.lwjgl.",
    "oshi.",
    "kotlin.",
    "kotlinx.",
    "scala.",
    "org.objectweb.",
    "com.llamalad7.mixinextras.",
    "org.slf4j.",
    "joptsimple.",
    "LaunchWrapper",
    "net.minecraft.launchwrapper.",
    "MC-BOOTSTRAP",
)

_PLATFORM_JAR_RE = re.compile(
    r"^(?:"
    r"(?:client|server|minecraft)-\d"  # Minecraft itself: client-1.20.1-..., minecraft-1.20.1-client...
    r"|forge-\d|neoforge-\d|fmlcore-|fmlloader-|fmlearlydisplay-|javafmllanguage-|lowcodelanguage-"
    r"|mclanguage-|loader-\d|fabric-loader-|quilt-loader-|sponge-mixin-|mixin-\d|modlauncher-"
    r"|securejarhandler-|bootstraplauncher-|eventbus-|coremods-|datafixerupper-|brigadier-|authlib-"
    r"|lwjgl|guava-|netty-|gson-|log4j-|fastutil-|jopt-simple-|asm-|intermediary"
    r")",
    re.IGNORECASE,
)

LIBRARY_MODS: frozenset[str] = frozenset(
    {
        "fabric-api",
        "fabric_api",
        "quilted_fabric_api",
        "qsl",
        "architectury",
        "kotlinforforge",
        "fabric-language-kotlin",
        "forge",
        "neoforge",
        "minecraft",
        "fml",
        "fabricloader",
        "java",
    }
)
"""Mods/runtimes that appear in many traces because they dispatch events.

Their presence alone is weak evidence and they are never reported as the
sole suspect."""


@dataclass(slots=True)
class Frame:
    """One ``at ...`` line of a stack trace."""

    raw: str
    class_name: str
    method: str
    jar: str | None = None
    module: str | None = None
    module_version: str | None = None
    mixin_configs: list[str] = field(default_factory=list)

    @property
    def package(self) -> str:
        """Package part of :attr:`class_name` (may be empty)."""
        return self.class_name.rpartition(".")[0]

    @property
    def is_platform(self) -> bool:
        """True when the frame belongs to Java, Minecraft or the loader itself."""
        if self.module and self.module not in LIBRARY_MODS and self.module != "minecraft":
            return False
        if self.jar and not is_platform_jar(self.jar):
            return False
        return is_platform_class(self.class_name)


@dataclass(slots=True)
class ExceptionInfo:
    """An exception header line and the frames that follow it."""

    type: str
    message: str
    line_index: int
    is_cause: bool = False
    frames: list[Frame] = field(default_factory=list)

    @property
    def simple_type(self) -> str:
        """Class name without the package, e.g. ``NoSuchMethodError``."""
        return self.type.rpartition(".")[2]

    def header(self) -> str:
        """``type: message`` as printed by Java."""
        return f"{self.type}: {self.message}" if self.message else self.type


@dataclass(slots=True)
class Suspect:
    """A component referenced by stack frames."""

    key: str
    kind: str
    """``"mod"`` (module name), ``"jar"``, ``"mixin"`` or ``"package"``."""
    count: int
    mod_id: str | None = None


def is_platform_class(class_name: str) -> bool:
    """True for classes from Java, Minecraft, mod loaders and common libraries."""
    if "." not in class_name:
        return True
    return class_name.startswith(PLATFORM_PACKAGES)


def clean_jar_name(jar: str) -> str:
    """Strip Forge's ``%23123!/:?`` / ``:?`` decorations from a jar reference."""
    jar = jar.strip()
    for sep in ("%23", "#", "!/", ":"):
        index = jar.find(sep)
        if index > 0:
            jar = jar[:index]
    return jar.strip()


def is_platform_jar(jar: str) -> bool:
    """True when a jar reference points at Minecraft, the loader or a library."""
    name = clean_jar_name(jar).lower()
    if not name.endswith(".jar"):
        # "[?:?]", "[?:1.8.0_51]", "[Foo.class:?]" and similar carry no jar info.
        return True
    return bool(_PLATFORM_JAR_RE.match(name))


def parse_frame(line: str) -> Frame | None:
    """Parse a single ``at ...`` line, or return ``None``."""
    match = _FRAME_RE.match(line)
    if not match:
        return None
    target = match.group("target")
    module = module_version = None
    if "/" in target:
        parts = target.split("/")
        qualified = parts[-1]
        for part in parts[:-1]:
            module_match = _MODULE_RE.match(part)
            if module_match:
                module = module_match.group("mod")
                module_version = module_match.group("ver")
    else:
        qualified = target
    class_name, _, method = qualified.rpartition(".")
    jar = match.group("jar")
    transformers = match.group("transformers") or ""
    return Frame(
        raw=line.strip(),
        class_name=class_name or qualified,
        method=method,
        jar=clean_jar_name(jar) if jar else None,
        module=module,
        module_version=module_version,
        mixin_configs=_MIXIN_IN_TRANSFORMERS.findall(transformers),
    )


def parse_exceptions(lines: list[str]) -> list[ExceptionInfo]:
    """Find every exception header in ``lines`` and attach following frames."""
    exceptions: list[ExceptionInfo] = []
    current: ExceptionInfo | None = None
    for index, line in enumerate(lines):
        frame = parse_frame(line)
        if frame is not None:
            if current is not None:
                current.frames.append(frame)
            continue
        match = _EXCEPTION_RE.match(line)
        if match:
            current = ExceptionInfo(
                type=match.group("type"),
                message=(match.group("msg") or "").strip(),
                line_index=index,
                is_cause=bool(match.group("caused")),
            )
            exceptions.append(current)
    return exceptions


def root_cause(exceptions: list[ExceptionInfo]) -> ExceptionInfo | None:
    """The deepest ``Caused by`` of the first exception chain."""
    if not exceptions:
        return None
    chain = [exceptions[0]]
    for exc in exceptions[1:]:
        if not exc.is_cause:
            break
        chain.append(exc)
    return chain[-1]


def find_suspects(
    frames: list[Frame],
    jar_to_mod: dict[str, str] | None = None,
    mixin_to_mod: dict[str, str] | None = None,
) -> list[Suspect]:
    """Count references to non-platform components in ``frames``.

    Args:
        frames: Stack frames to inspect.
        jar_to_mod: Optional map of jar file name (lower case) to mod ID,
            built from jar metadata, used to turn jar names into mod IDs.
        mixin_to_mod: Optional map of mixin config name to mod ID.

    Returns:
        Suspects ordered by reference count, most referenced first.
    """
    jar_to_mod = jar_to_mod or {}
    mixin_to_mod = mixin_to_mod or {}
    counts: Counter[tuple[str, str]] = Counter()
    mod_ids: dict[tuple[str, str], str | None] = {}
    for frame in frames:
        if frame.module and frame.module not in ("minecraft",):
            key = ("mod", frame.module)
            counts[key] += 1
            mod_ids[key] = frame.module
        elif frame.jar and not is_platform_jar(frame.jar):
            key = ("jar", frame.jar)
            counts[key] += 1
            mod_ids[key] = jar_to_mod.get(frame.jar.lower())
        elif not is_platform_class(frame.class_name):
            package = ".".join(frame.class_name.split(".")[:3])
            key = ("package", package)
            counts[key] += 1
            mod_ids[key] = None
        for config in frame.mixin_configs:
            key = ("mixin", config)
            counts[key] += 1
            mod_ids[key] = mixin_to_mod.get(config)
    suspects = [
        Suspect(key=name, kind=kind, count=count, mod_id=mod_ids[(kind, name)])
        for (kind, name), count in counts.items()
    ]
    suspects.sort(key=lambda s: (-s.count, s.kind, s.key))
    return suspects


def guess_mod_from_mixin_config(config: str) -> str | None:
    """Return the leading part of a mixin config name, e.g. ``examplemod``.

    This is a naming convention, not a guarantee; callers must present the
    result as unverified unless jar metadata confirms it.
    """
    name = config.removesuffix(".json")
    for marker in (".mixins", "-mixins", "_mixins", ".mixin", "-mixin", "_mixin"):
        if marker in name:
            prefix = name.split(marker)[0]
            return prefix or None
    if name.startswith("mixins."):
        rest = name[len("mixins.") :].split(".")[0]
        return rest or None
    return None
