"""Tests for detection, privacy and stack-trace helpers."""

from __future__ import annotations

import pytest

from modpack_analyzer.models import DocumentKind
from modpack_analyzer.utils.detection import (
    class_file_to_java,
    detect_document_kind,
    java_major_version,
    parse_memory_flag,
    required_java_for_minecraft,
)
from modpack_analyzer.utils.privacy import Redactor
from modpack_analyzer.utils.stacktrace import (
    find_suspects,
    guess_mod_from_mixin_config,
    is_platform_jar,
    parse_exceptions,
    parse_frame,
    root_cause,
)


@pytest.mark.parametrize(("value", "major"), [("1.8.0_421", 8), ("17.0.12", 17), ("21", 21), ("25.0.1+9", 25), ("", None), ("abc", None)])
def test_java_major_version(value: str, major: int | None) -> None:
    assert java_major_version(value) == major


def test_class_file_mapping() -> None:
    assert class_file_to_java(52.0) == 8
    assert class_file_to_java(61.0) == 17
    assert class_file_to_java(65.0) == 21
    assert class_file_to_java(40.0) is None


@pytest.mark.parametrize(
    ("mc", "java"),
    [("1.12.2", 8), ("1.16.5", 8), ("1.17.1", 16), ("1.18.2", 17), ("1.20.4", 17), ("1.20.5", 21), ("1.21.1", 21), ("1.22", None), ("26.1", None), ("24w10a", None)],
)
def test_required_java(mc: str, java: int | None) -> None:
    assert required_java_for_minecraft(mc) == java


def test_memory_flag() -> None:
    assert parse_memory_flag("-Xms1G -Xmx4G") == 4096
    assert parse_memory_flag("-Xmx3072M") == 3072
    assert parse_memory_flag("-Xmx2097152k") == 2048
    assert parse_memory_flag("-Xms1G") is None


def test_document_kind_detection() -> None:
    assert detect_document_kind("crash-x.txt", "---- Minecraft Crash Report ----\n") is DocumentKind.CRASH_REPORT
    assert detect_document_kind("hs_err_pid1.log", "#\n") is DocumentKind.JVM_CRASH
    assert detect_document_kind("anything.txt", "[10:00:00] [main/INFO]: hi\n") is DocumentKind.LATEST_LOG
    assert detect_document_kind("debug.log", "[10:00:00] [main/DEBUG]: hi\n") is DocumentKind.DEBUG_LOG
    assert detect_document_kind("notes.txt", "hello\n") is DocumentKind.UNKNOWN


def test_redaction() -> None:
    r = Redactor(player_names=["TestPlayer", "ab"])
    text = (
        r"C:\Users\alice\AppData\Roaming\.minecraft and /home/bob/.minecraft and /Users/carol/Library "
        "--accessToken eyJhbGciOi.secret --uuid, 0123456789abcdef, Setting user: TestPlayer, "
        "mail alice@example.com, Connecting to 203.0.113.5, 25565 and 198.51.100.7:25565, version 14.23.5.2860, ab"
    )
    out = r.redact(text)
    for secret in ("alice", "bob", "carol", "eyJhbGciOi", "0123456789abcdef", "TestPlayer", "203.0.113.5", "198.51.100.7"):
        assert secret not in out, secret
    assert "14.23.5.2860" in out  # version numbers are not IP addresses
    assert out.endswith(", ab")  # names shorter than 3 characters are not redacted
    assert Redactor(enabled=False).redact(text) == text


def test_parse_frame_variants() -> None:
    modern = parse_frame(
        "\tat TRANSFORMER/fictionaddon@2.0.0/com.example.Guard.tick(Guard.java:88) ~[fictionaddon-2.0.0.jar%23190!/:?] {re:classloading,pl:mixin:APP:fictionaddon.mixins.json:GuardMixin,pl:mixin:A}"
    )
    assert modern is not None
    assert (modern.module, modern.module_version, modern.class_name, modern.method) == ("fictionaddon", "2.0.0", "com.example.Guard", "tick")
    assert modern.jar == "fictionaddon-2.0.0.jar"
    assert modern.mixin_configs == ["fictionaddon.mixins.json"]
    assert not modern.is_platform

    fabric = parse_frame("\tat net.minecraft.class_310.method_1574(class_310.java:42) ~[minecraft-1.20.1-client-intermediary.jar:?]")
    assert fabric is not None and fabric.is_platform

    legacy = parse_frame("\tat com.example.Foo.bar(Foo.java:10) ~[Foo.class:?]")
    assert legacy is not None and legacy.jar == "Foo.class" and not legacy.is_platform
    assert parse_frame("not a frame") is None


def test_platform_jars() -> None:
    assert is_platform_jar("client-1.20.1-20230612.114412-srg.jar%23233!/:?")
    assert is_platform_jar("fabric-loader-0.15.11.jar")
    assert is_platform_jar("?")
    assert not is_platform_jar("clientsidetweaks-1.0.jar")
    assert not is_platform_jar("examplemod-1.0.jar")


def test_exception_chain_and_root_cause() -> None:
    lines = [
        "java.lang.RuntimeException: outer",
        "\tat a.B.c(B.java:1)",
        "Caused by: java.lang.IllegalStateException: middle",
        "Caused by: java.lang.ClassNotFoundException: com.example.Missing",
        "\tat x.Y.z(Y.java:2)",
    ]
    exceptions = parse_exceptions(lines)
    assert [e.simple_type for e in exceptions] == ["RuntimeException", "IllegalStateException", "ClassNotFoundException"]
    assert root_cause(exceptions).message == "com.example.Missing"
    assert len(exceptions[2].frames) == 1


def test_find_suspects_prefers_strong_evidence() -> None:
    frames = [
        parse_frame("\tat com.example.a.Impl.run(Impl.java:1) ~[modone-1.0.jar:?]"),
        parse_frame("\tat com.example.a.Impl.run2(Impl.java:2) ~[modone-1.0.jar:?]"),
        parse_frame("\tat org.other.thing.Util.go(Util.java:3) ~[?:?]"),
        parse_frame("\tat net.minecraft.Foo.bar(Foo.java:4) ~[client-1.20.1.jar:?]"),
    ]
    suspects = find_suspects([f for f in frames if f], jar_to_mod={"modone-1.0.jar": "modone"})
    assert suspects[0].key == "modone-1.0.jar" and suspects[0].mod_id == "modone" and suspects[0].count == 2
    assert suspects[1].kind == "package" and suspects[1].mod_id is None


@pytest.mark.parametrize(
    ("config", "mod"),
    [("examplemod.mixins.json", "examplemod"), ("mixins.fictionmod.json", "fictionmod"), ("fiction-mod.mixin.json", "fiction-mod"), ("weird.json", None)],
)
def test_guess_mod_from_mixin_config(config: str, mod: str | None) -> None:
    assert guess_mod_from_mixin_config(config) == mod
