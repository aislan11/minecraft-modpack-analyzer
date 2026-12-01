"""Read mod metadata from a ``mods/`` folder without executing anything.

Each ``.jar`` is opened as a ZIP archive and only these small text entries are
read (never extracted to disk, never loaded as code):

* ``fabric.mod.json`` (Fabric)
* ``quilt.mod.json`` (Quilt)
* ``META-INF/mods.toml`` (Forge 1.13+ and NeoForge before 20.5)
* ``META-INF/neoforge.mods.toml`` (NeoForge 20.5+)
* ``mcmod.info`` (Forge 1.12.2 and older)
* ``META-INF/MANIFEST.MF`` (only for ``MixinConfigs`` and ``Implementation-Version``)

Entries larger than :data:`MAX_ENTRY_BYTES` and encrypted entries are skipped.
Nested (jar-in-jar) dependencies are not opened.
"""

from __future__ import annotations

import json
import re
import tomllib
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from modpack_analyzer.models import ModInfo

MAX_ENTRY_BYTES = 1_000_000
MAX_JARS = 3_000
_METADATA_FILES = (
    "fabric.mod.json",
    "quilt.mod.json",
    "META-INF/mods.toml",
    "META-INF/neoforge.mods.toml",
    "mcmod.info",
)


@dataclass(slots=True)
class ModFolderScan:
    """Result of scanning a ``mods`` directory."""

    mods: list[ModInfo] = field(default_factory=list)
    jar_count: int = 0
    disabled: list[str] = field(default_factory=list)
    without_metadata: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _read_entry(archive: zipfile.ZipFile, name: str) -> str | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_ENTRY_BYTES or info.flag_bits & 0x1:
        return None
    with archive.open(info) as handle:
        data = handle.read(MAX_ENTRY_BYTES + 1)
    if len(data) > MAX_ENTRY_BYTES:
        return None
    return data.decode("utf-8", errors="replace")


def _manifest_values(text: str | None) -> dict[str, str]:
    if not text:
        return {}
    values: dict[str, str] = {}
    last_key: str | None = None
    for line in text.splitlines():
        if line.startswith(" ") and last_key:
            values[last_key] += line[1:]
            continue
        key, sep, value = line.partition(":")
        if sep:
            last_key = key.strip()
            values[last_key] = value.strip()
    return values


def _lenient_json(text: str) -> Any:
    try:
        return json.loads(text, strict=False)
    except json.JSONDecodeError:
        # Some mods ship comments or trailing commas; strip the common cases.
        cleaned = re.sub(r"^\s*//.*$", "", text, flags=re.MULTILINE)
        cleaned = re.sub(r",(\s*[}\]])", r"\1", cleaned)
        return json.loads(cleaned, strict=False)


def _mixins_from_json(value: Any) -> list[str]:
    configs: list[str] = []
    if isinstance(value, str):
        configs.append(value)
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str):
                configs.append(item)
            elif isinstance(item, dict) and isinstance(item.get("config"), str):
                configs.append(item["config"])
    return configs


def parse_fabric_mod_json(text: str, file_name: str) -> list[ModInfo]:
    """Parse ``fabric.mod.json``."""
    data = _lenient_json(text)
    if not isinstance(data, dict) or not isinstance(data.get("id"), str):
        return []
    depends = data.get("depends") or {}
    return [
        ModInfo(
            mod_id=data["id"],
            version=str(data.get("version")) if data.get("version") is not None else None,
            name=data.get("name") if isinstance(data.get("name"), str) else None,
            file_name=file_name,
            source="jar_metadata",
            mixin_configs=_mixins_from_json(data.get("mixins")),
            dependencies=sorted(depends) if isinstance(depends, dict) else [],
        )
    ]


def parse_quilt_mod_json(text: str, file_name: str) -> list[ModInfo]:
    """Parse ``quilt.mod.json``."""
    data = _lenient_json(text)
    loader = data.get("quilt_loader") if isinstance(data, dict) else None
    if not isinstance(loader, dict) or not isinstance(loader.get("id"), str):
        return []
    metadata = loader.get("metadata") or {}
    deps: list[str] = []
    for dep in loader.get("depends") or []:
        if isinstance(dep, str):
            deps.append(dep)
        elif isinstance(dep, dict) and isinstance(dep.get("id"), str):
            deps.append(dep["id"])
    return [
        ModInfo(
            mod_id=loader["id"],
            version=str(loader.get("version")) if loader.get("version") is not None else None,
            name=metadata.get("name") if isinstance(metadata, dict) else None,
            file_name=file_name,
            source="jar_metadata",
            mixin_configs=_mixins_from_json(data.get("mixin")),
            dependencies=deps,
        )
    ]


def parse_mods_toml(text: str, file_name: str, manifest: dict[str, str] | None = None) -> list[ModInfo]:
    """Parse Forge/NeoForge ``mods.toml``.

    ``${file.jarVersion}`` is resolved from the jar manifest when possible.
    """
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return _parse_mods_toml_fallback(text, file_name)
    manifest = manifest or {}
    mixins = [m["config"] for m in data.get("mixins", []) if isinstance(m, dict) and isinstance(m.get("config"), str)]
    mods: list[ModInfo] = []
    dependencies = data.get("dependencies") or {}
    for entry in data.get("mods") or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("modId"), str):
            continue
        version = entry.get("version")
        if isinstance(version, str) and "${file.jarVersion}" in version:
            version = manifest.get("Implementation-Version") or None
        deps_for_mod = dependencies.get(entry["modId"]) if isinstance(dependencies, dict) else None
        dep_ids = [
            d["modId"]
            for d in deps_for_mod or []
            if isinstance(d, dict) and isinstance(d.get("modId"), str)
        ]
        mods.append(
            ModInfo(
                mod_id=entry["modId"],
                version=str(version) if version else None,
                name=entry.get("displayName") if isinstance(entry.get("displayName"), str) else None,
                file_name=file_name,
                source="jar_metadata",
                mixin_configs=list(mixins),
                dependencies=dep_ids,
            )
        )
    return mods


def _parse_mods_toml_fallback(text: str, file_name: str) -> list[ModInfo]:
    """Very small regex fallback for malformed ``mods.toml`` files."""
    mods = []
    for match in re.finditer(r'modId\s*=\s*"([^"]+)"', text):
        mods.append(ModInfo(mod_id=match.group(1), file_name=file_name, source="jar_metadata"))
    return mods[:1]


def parse_mcmod_info(text: str, file_name: str) -> list[ModInfo]:
    """Parse legacy ``mcmod.info`` (list or ``{"modList": [...]}``)."""
    try:
        data = _lenient_json(text)
    except json.JSONDecodeError:
        return []
    entries = data.get("modList") if isinstance(data, dict) else data
    mods: list[ModInfo] = []
    for entry in entries or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("modid"), str):
            continue
        deps = entry.get("requiredMods") or entry.get("dependencies") or []
        mods.append(
            ModInfo(
                mod_id=entry["modid"],
                version=str(entry.get("version")) if entry.get("version") else None,
                name=entry.get("name") if isinstance(entry.get("name"), str) else None,
                file_name=file_name,
                source="jar_metadata",
                dependencies=[d.split("@")[0] for d in deps if isinstance(d, str)],
            )
        )
    return mods


def read_jar_metadata(path: Path) -> list[ModInfo]:
    """Read mod metadata from one jar. Raises ``zipfile.BadZipFile``/``OSError`` on bad files."""
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        manifest = _manifest_values(_read_entry(archive, "META-INF/MANIFEST.MF")) if "META-INF/MANIFEST.MF" in names else {}
        mods: list[ModInfo] = []
        for meta in _METADATA_FILES:
            if meta not in names:
                continue
            text = _read_entry(archive, meta)
            if text is None:
                continue
            try:
                if meta == "fabric.mod.json":
                    found = parse_fabric_mod_json(text, path.name)
                elif meta == "quilt.mod.json":
                    found = parse_quilt_mod_json(text, path.name)
                elif meta.endswith("mods.toml"):
                    found = parse_mods_toml(text, path.name, manifest)
                else:
                    found = parse_mcmod_info(text, path.name)
            except (ValueError, TypeError, AttributeError):
                continue
            if found:
                mods = found
                break
        manifest_mixins = [c.strip() for c in manifest.get("MixinConfigs", "").split(",") if c.strip()]
        for mod in mods:
            for config in manifest_mixins:
                if config not in mod.mixin_configs:
                    mod.mixin_configs.append(config)
        return mods


def scan_mods_folder(folder: Path) -> ModFolderScan:
    """Read metadata from every ``*.jar`` directly inside ``folder``."""
    scan = ModFolderScan()
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        scan.notes.append(f"Could not list mods folder: {exc.strerror or exc}")
        return scan
    for entry in entries:
        name = entry.name
        lower = name.lower()
        if lower.endswith(".jar.disabled") or lower.endswith(".disabled"):
            scan.disabled.append(name)
            continue
        if not lower.endswith(".jar") or not entry.is_file():
            continue
        scan.jar_count += 1
        if scan.jar_count > MAX_JARS:
            scan.notes.append(f"More than {MAX_JARS} jars; the rest were not inspected.")
            break
        try:
            mods = read_jar_metadata(entry)
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError):
            scan.unreadable.append(name)
            continue
        if mods:
            scan.mods.extend(mods)
        else:
            scan.without_metadata.append(name)
    return scan
