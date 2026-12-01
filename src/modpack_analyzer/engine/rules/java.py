"""Java version incompatibilities."""

from __future__ import annotations

import re

from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, Rule, register
from modpack_analyzer.engine.rules._helpers import platform_owner
from modpack_analyzer.models import Confidence, Diagnosis, Evidence, Loader, Severity, Status
from modpack_analyzer.utils.detection import class_file_to_java, required_java_for_minecraft

_UNSUPPORTED_CLASS = re.compile(
    r"UnsupportedClassVersionError: (?P<cls>\S+) has been compiled by a more recent version of the Java "
    r"(?:Runtime|Environment) \(class file version (?P<need>[\d.]+)\), this version of the Java Runtime "
    r"only recognizes class file versions up to (?P<have>[\d.]+)"
)
_OLD_UNSUPPORTED = re.compile(r"UnsupportedClassVersionError: (?P<cls>\S+) ?: Unsupported major\.minor version (?P<need>\d+)\.\d+")
_FORGE_112_JAVA9 = re.compile(
    r"class jdk\.internal\.loader\.ClassLoaders\$AppClassLoader cannot be cast to class java\.net\.URLClassLoader"
)
_FABRIC_JAVA = re.compile(
    r"requires (?P<range>.+?) of (?:mod )?(?:'[^']*' \(java\)|java), but only the wrong version is present: (?P<have>[^!]+)!"
)

_DOWNLOAD_HINT = (
    "Install the required Java version (for example an OpenJDK build such as Eclipse Temurin) "
    "and select it in your launcher's Java settings. Most launchers can also download the "
    "correct Java automatically."
)


@register
class JavaVersionRule(Rule):
    """Detects a Java runtime that is too old or too new for the game or a mod."""

    rule_id = "java.version_mismatch"
    title = "Wrong Java version"
    summary = "UnsupportedClassVersionError, Forge 1.12.2 on Java 9+, Fabric java dependency errors, environment checks."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        diagnoses: list[Diagnosis] = []

        for match in ctx.search(_UNSUPPORTED_CLASS, problems_only=False, limit=20):
            need = class_file_to_java(float(match.match.group("need")))
            have = class_file_to_java(float(match.match.group("have")))
            cls = match.match.group("cls").replace("/", ".")
            owner = platform_owner(cls)
            component = owner or f"code in {cls.rsplit('.', 1)[0]}"
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"Java {have} is too old: Java {need} or newer is required",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component=component,
                    explanation=(
                        f"The class {cls} was compiled for Java {need}, but the game is running on Java "
                        f"{have}. Java cannot load code built for a newer version."
                        + (
                            ""
                            if owner
                            else " The class does not belong to Minecraft or the mod loader, so a mod "
                            "probably requires a newer Java than the rest of the pack."
                        )
                    ),
                    steps=[
                        f"Run the game with Java {need} or newer.",
                        _DOWNLOAD_HINT,
                        "If only one mod needs the newer Java, check that you downloaded the build "
                        "of that mod made for your Minecraft version.",
                    ],
                    evidence=[ctx.evidence_for(match)],
                )
            )

        for match in ctx.search(_OLD_UNSUPPORTED, problems_only=False, limit=20):
            need = class_file_to_java(float(match.match.group("need")))
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"Java is too old: Java {need} or newer is required",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component=platform_owner(match.match.group("cls")) or "Java",
                    explanation=f"Code was compiled for Java {need}, which is newer than the Java running the game.",
                    steps=[f"Run the game with Java {need} or newer.", _DOWNLOAD_HINT],
                    evidence=[ctx.evidence_for(match)],
                )
            )

        forge_java9 = ctx.search(_FORGE_112_JAVA9, problems_only=False, limit=5)
        if forge_java9:
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title="Forge 1.12.2 (or older) is running on Java 9 or newer",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component="Java",
                    explanation=(
                        "This ClassCastException is the classic symptom of Minecraft Forge 1.12.2 and older "
                        "being started with Java 9 or newer. Those Forge versions only work on Java 8."
                    ),
                    steps=[
                        "Run the game with Java 8 (64-bit).",
                        _DOWNLOAD_HINT,
                        "Alternatively use a launcher or loader fork that supports newer Java for 1.12.2.",
                    ],
                    evidence=[ctx.evidence_for(m) for m in forge_java9],
                )
            )

        for match in ctx.search(_FABRIC_JAVA, problems_only=False, limit=5):
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"A mod requires Java {match.match.group('range')}",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component="Java",
                    explanation=(
                        f"The mod loader reports that a mod requires Java {match.match.group('range')}, "
                        f"but Java {match.match.group('have').strip()} is installed."
                    ),
                    steps=[f"Run the game with Java {match.match.group('range')}.", _DOWNLOAD_HINT],
                    evidence=[ctx.evidence_for(match)],
                )
            )

        if not diagnoses:
            diagnoses.extend(self._environment_check(ctx))
        return diagnoses

    def _environment_check(self, ctx: AnalysisContext) -> list[Diagnosis]:
        env = ctx.environment
        running = env.java_major
        if running is None or env.minecraft_version is None:
            return []
        evidence = [
            Evidence(
                source=env.sources.get("java_version", "environment"),
                text=f"Java version: {env.java_version}",
            ),
            Evidence(
                source=env.sources.get("minecraft_version", "environment"),
                text=f"Minecraft version: {env.minecraft_version}",
            ),
        ]
        required = required_java_for_minecraft(env.minecraft_version)
        if required is not None and running < required:
            return [
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"Minecraft {env.minecraft_version} needs Java {required}, but Java {running} was detected",
                    severity=Severity.HIGH,
                    confidence=Confidence.MEDIUM,
                    status=Status.HYPOTHESIS,
                    component="Java",
                    explanation=(
                        f"Minecraft {env.minecraft_version} requires Java {required} or newer. The logs report "
                        f"Java {env.java_version}. If the game fails to start, this is the most likely reason."
                    ),
                    steps=[f"Run the game with Java {required} or newer.", _DOWNLOAD_HINT],
                    evidence=evidence,
                )
            ]
        if (
            env.loader is Loader.FORGE
            and env.minecraft_version in ("1.12.2", "1.12.1", "1.12")
            and running > 8
        ):
            return [
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"Forge {env.minecraft_version} is running on Java {running}",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.MEDIUM,
                    status=Status.HYPOTHESIS,
                    component="Java",
                    explanation=(
                        "Forge for Minecraft 1.12.2 officially supports only Java 8. Newer Java versions "
                        "usually make it crash at startup unless a compatibility fork is used."
                    ),
                    steps=["Run the game with Java 8 (64-bit).", _DOWNLOAD_HINT],
                    evidence=evidence,
                )
            ]
        return []
