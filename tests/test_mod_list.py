"""Tests for reading mod metadata from jars."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import make_jar

from modpack_analyzer.parser.mod_list import MAX_ENTRY_BYTES, read_jar_metadata, scan_mods_folder


def test_fabric_metadata_with_mixins(tmp_path: Path) -> None:
    meta = {
        "schemaVersion": 1,
        "id": "examplemod",
        "version": "1.4.0",
        "name": "Example Mod",
        "mixins": ["examplemod.mixins.json", {"config": "examplemod.client.mixins.json", "environment": "client"}],
        "depends": {"fabricloader": ">=0.15", "fabric-api": "*"},
    }
    jar = make_jar(tmp_path, "examplemod.jar", {"fabric.mod.json": json.dumps(meta)})
    [mod] = read_jar_metadata(jar)
    assert (mod.mod_id, mod.version, mod.name) == ("examplemod", "1.4.0", "Example Mod")
    assert mod.mixin_configs == ["examplemod.mixins.json", "examplemod.client.mixins.json"]
    assert mod.dependencies == ["fabric-api", "fabricloader"]
    assert mod.source == "jar_metadata"


def test_lenient_json_with_trailing_comma(tmp_path: Path) -> None:
    jar = make_jar(tmp_path, "a.jar", {"fabric.mod.json": '{"schemaVersion": 1, "id": "lenient", "version": "1",}'})
    assert read_jar_metadata(jar)[0].mod_id == "lenient"


def test_forge_mods_toml_resolves_jar_version(tmp_path: Path) -> None:
    toml = """
modLoader="javafml"
loaderVersion="[47,)"
license="MIT"
[[mods]]
modId="fictionlib"
version="${file.jarVersion}"
displayName="Fiction Lib"
[[dependencies.fictionlib]]
modId="forge"
mandatory=true
versionRange="[47,)"
"""
    manifest = "Manifest-Version: 1.0\nImplementation-Version: 2.1.0\nMixinConfigs: fictionlib.mixins.json\n"
    jar = make_jar(tmp_path, "fictionlib.jar", {"META-INF/mods.toml": toml, "META-INF/MANIFEST.MF": manifest})
    [mod] = read_jar_metadata(jar)
    assert (mod.mod_id, mod.version, mod.name) == ("fictionlib", "2.1.0", "Fiction Lib")
    assert mod.dependencies == ["forge"]
    assert mod.mixin_configs == ["fictionlib.mixins.json"]


def test_neoforge_mods_toml(tmp_path: Path) -> None:
    toml = 'modLoader="javafml"\nloaderVersion="[4,)"\nlicense="MIT"\n[[mods]]\nmodId="neoaddon"\nversion="3.0"\n[[mixins]]\nconfig="neoaddon.mixins.json"\n'
    jar = make_jar(tmp_path, "neo.jar", {"META-INF/neoforge.mods.toml": toml})
    [mod] = read_jar_metadata(jar)
    assert mod.mod_id == "neoaddon" and mod.mixin_configs == ["neoaddon.mixins.json"]


def test_malformed_toml_falls_back(tmp_path: Path) -> None:
    jar = make_jar(tmp_path, "bad.jar", {"META-INF/mods.toml": 'modId="brokentoml"\nthis is = = not toml'})
    assert read_jar_metadata(jar)[0].mod_id == "brokentoml"


def test_legacy_mcmod_info(tmp_path: Path) -> None:
    info = json.dumps([{"modid": "oldmod", "name": "Old Mod", "version": "1.0", "requiredMods": ["baubles@[1.5,)"]}])
    [mod] = read_jar_metadata(make_jar(tmp_path, "old.jar", {"mcmod.info": info}))
    assert (mod.mod_id, mod.version, mod.dependencies) == ("oldmod", "1.0", ["baubles"])


def test_quilt_metadata(tmp_path: Path) -> None:
    meta = {"schema_version": 1, "quilt_loader": {"id": "quiltmod", "version": "0.5", "metadata": {"name": "Q"}, "depends": ["qsl", {"id": "minecraft"}]}, "mixin": "quiltmod.mixins.json"}
    [mod] = read_jar_metadata(make_jar(tmp_path, "q.jar", {"quilt.mod.json": json.dumps(meta)}))
    assert (mod.mod_id, mod.mixin_configs, mod.dependencies) == ("quiltmod", ["quiltmod.mixins.json"], ["qsl", "minecraft"])


def test_oversized_metadata_is_skipped(tmp_path: Path) -> None:
    huge = '{"id": "big", "version": "1", "pad": "' + "x" * (MAX_ENTRY_BYTES + 10) + '"}'
    assert read_jar_metadata(make_jar(tmp_path, "big.jar", {"fabric.mod.json": huge})) == []


def test_scan_folder_reports_bad_and_disabled_files(tmp_path: Path) -> None:
    mods = tmp_path / "mods"
    make_jar(mods, "good.jar", {"fabric.mod.json": '{"id": "good", "version": "1"}'})
    make_jar(mods, "library.jar", {"com/example/Lib.class": "not really a class"})
    (mods / "corrupt.jar").write_bytes(b"this is not a zip file")
    (mods / "old.jar.disabled").write_bytes(b"")
    (mods / "readme.txt").write_text("ignored", encoding="utf-8")
    scan = scan_mods_folder(mods)
    assert [m.mod_id for m in scan.mods] == ["good"]
    assert scan.jar_count == 3
    assert scan.unreadable == ["corrupt.jar"]
    assert scan.without_metadata == ["library.jar"]
    assert scan.disabled == ["old.jar.disabled"]


def test_scan_never_extracts_files(tmp_path: Path) -> None:
    mods = tmp_path / "mods"
    make_jar(mods, "evil.jar", {"../../escape.txt": "x", "fabric.mod.json": '{"id": "evil", "version": "1"}'})
    before = sorted(p.name for p in tmp_path.rglob("*"))
    scan_mods_folder(mods)
    assert sorted(p.name for p in tmp_path.rglob("*")) == before
