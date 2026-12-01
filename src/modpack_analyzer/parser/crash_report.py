"""Parser for Minecraft crash reports (``crash-reports/crash-*.txt``).

Extracts the description, the exception and its stack trace, the "Suspected
Mods" line written by modern Forge/NeoForge, system details (Minecraft and
Java versions, OS, memory flags, GPU) and the mod list in any of the formats
used by Forge 1.12.2, Forge/NeoForge 1.13+, Fabric and Quilt.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from modpack_analyzer.models import Document, DocumentKind, Loader, LogEntry, ModInfo
from modpack_analyzer.utils.detection import (
    detect_player_names,
    update_environment_from_crash_header,
)

_DESCRIPTION = re.compile(r"^Description:\s*(?P<d>.*)$")
_SUSPECTED = re.compile(r"^\s*Suspected Mods?:\s*(?P<v>.*)$")
_BRAND = re.compile(r"brand changed to '(?P<b>[\w\-]+)'")
# Forge/NeoForge 1.13+ mod list row:
#   examplemod-1.0.jar |Example Mod |examplemod |1.0.0 |DONE |Manifest: NOSIGNATURE
_FORGE_ROW = re.compile(
    r"^\t\t(?P<file>[^|\t][^|]*?)\s*\|(?P<name>[^|]*)\|(?P<id>[^|]*)\|(?P<ver>[^|]*)\|(?P<state>[^|]*)\|"
)
_FABRIC_ROW = re.compile(r"^\t\t(?P<id>[A-Za-z0-9_\-.]+): (?P<rest>.+)$")
_MOD_SECTION_HEADERS = ("Fabric Mods:", "Quilt Mods:")
MAX_CRASH_LINES = 200_000


def _split_table_row(line: str) -> list[str]:
    cells = line.strip().strip("|").split("|")
    return [c.strip() for c in cells]


def _parse_pipe_table(lines: list[str], start: int, source: str) -> list[ModInfo]:
    """Parse a markdown-style table whose header contains ``ID`` and ``Version``.

    Used by Forge 1.12.2 and Quilt crash reports.
    """
    header = _split_table_row(lines[start])
    lowered = [h.lower() for h in header]
    try:
        id_col = lowered.index("id")
        ver_col = lowered.index("version")
    except ValueError:
        return []
    name_col = lowered.index("mod") if "mod" in lowered else None
    file_col = next((lowered.index(c) for c in ("source", "file(s)", "file") if c in lowered), None)
    state_col = lowered.index("state") if "state" in lowered else None
    mods: list[ModInfo] = []
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if not stripped.startswith("|"):
            break
        cells = _split_table_row(stripped)
        if len(cells) <= max(id_col, ver_col) or set(cells[id_col]) <= set(":-"):
            continue
        mod = ModInfo(
            mod_id=cells[id_col],
            version=cells[ver_col] or None,
            name=cells[name_col] if name_col is not None and name_col < len(cells) else None,
            file_name=cells[file_col] if file_col is not None and file_col < len(cells) else None,
            source=source,
        )
        if state_col is not None and state_col < len(cells):
            # Forge 1.12.2 marks errored mods with a trailing "E" in the state column.
            mod.load_state = cells[state_col] or None
        mods.append(mod)
    return mods


def parse_crash_report_lines(lines: Iterable[str], source: str) -> Document:
    """Parse a crash report into a :class:`Document`.

    The exception block is also exposed as a single ``FATAL`` :class:`LogEntry`
    so diagnostic rules can treat logs and crash reports uniformly.
    """
    all_lines: list[str] = []
    truncated = False
    for raw in lines:
        if len(all_lines) >= MAX_CRASH_LINES:
            truncated = True
            break
        all_lines.append(raw.rstrip("\r\n"))

    doc = Document(path=source, kind=DocumentKind.CRASH_REPORT, total_lines=len(all_lines))
    doc.truncated = truncated
    env = doc.environment
    mod_source = f"{source} (crash report mod list)"

    description_index: int | None = None
    in_fabric_section = False
    brand: str | None = None
    for index, line in enumerate(all_lines):
        if description_index is None:
            match = _DESCRIPTION.match(line)
            if match:
                doc.crash_description = match.group("d").strip()
                description_index = index
                continue
        if doc.suspected_mods_text is None:
            match = _SUSPECTED.match(line)
            if match:
                block = [match.group("v").strip()]
                for follow in all_lines[index + 1 : index + 30]:
                    if not follow.startswith("\t") or follow.strip().startswith(("Stacktrace:", "at ")):
                        break
                    block.append(follow.strip())
                doc.suspected_mods_text = "\n".join(b for b in block if b)
        brand_match = _BRAND.search(line)
        if brand_match:
            brand = brand_match.group("b").lower()
        if "Setting user" in line or "--username" in line:
            doc.player_names |= detect_player_names(line)

        stripped = line.strip()
        if stripped in _MOD_SECTION_HEADERS or stripped.startswith(_MOD_SECTION_HEADERS):
            in_fabric_section = stripped.startswith("Fabric Mods")
            if stripped.startswith("Fabric Mods"):
                env.loader = env.loader if env.loader is not Loader.UNKNOWN else Loader.FABRIC
            elif stripped.startswith("Quilt Mods"):
                env.loader = Loader.QUILT
            continue
        if in_fabric_section:
            if line.startswith("\t\t") and not line.startswith("\t\t\t"):
                row = _FABRIC_ROW.match(line)
                if row:
                    rest = row.group("rest").strip()
                    name, _, version = rest.rpartition(" ")
                    doc.mods.append(
                        ModInfo(mod_id=row.group("id"), version=version or None, name=name or None, source=mod_source)
                    )
                continue
            if line.startswith("\t\t\t"):
                continue
            in_fabric_section = False
        row = _FORGE_ROW.match(line)
        if row and row.group("id").strip() and row.group("file").strip().lower().endswith(".jar"):
            doc.mods.append(
                ModInfo(
                    mod_id=row.group("id").strip(),
                    version=row.group("ver").strip() or None,
                    name=row.group("name").strip() or None,
                    file_name=row.group("file").strip(),
                    source=mod_source,
                )
            )
            continue
        if stripped.startswith("|") and "ID" in stripped and "Version" in stripped:
            doc.mods.extend(_parse_pipe_table(all_lines, index, mod_source))
            continue
        if line.startswith("\t") and ":" in line:
            update_environment_from_crash_header(env, line, source)

    if description_index is not None:
        block: list[str] = []
        started = False
        for line in all_lines[description_index + 1 :]:
            if not line.strip():
                if started:
                    break
                continue
            if line.startswith("A detailed walkthrough"):
                break
            started = True
            block.append(line)
        doc.crash_exception = block

    if doc.crash_exception:
        doc.entries.append(
            LogEntry(
                line_number=(description_index or 0) + 3,
                message=doc.crash_exception[0],
                level="FATAL",
                extra_lines=doc.crash_exception[1:],
            )
        )

    if env.loader is Loader.UNKNOWN and brand:
        mapping = {"fabric": Loader.FABRIC, "quilt": Loader.QUILT, "forge": Loader.FORGE, "neoforge": Loader.NEOFORGE}
        if brand in mapping:
            env.loader = mapping[brand]
            env.sources["loader"] = source
    if env.loader is Loader.FORGE and any(m.mod_id == "neoforge" for m in doc.mods):
        env.loader = Loader.NEOFORGE
    if env.loader is Loader.UNKNOWN and any("Is Modded: Probably not" in l for l in all_lines[-400:]):
        env.loader = Loader.VANILLA
        env.sources["loader"] = source
    java_mod = next((m for m in doc.mods if m.mod_id == "java" and m.version), None)
    if java_mod and env.java_version is None:
        env.java_version = java_mod.version
        env.sources["java_version"] = source
    if doc.mods and env.mod_count is None:
        env.mod_count = len(doc.mods)
        env.sources["mod_count"] = source
    doc.level_counts = {"FATAL": 1} if doc.crash_exception else {}
    if truncated:
        doc.notes.append(f"Crash report longer than {MAX_CRASH_LINES} lines; the rest was ignored.")
    return doc
