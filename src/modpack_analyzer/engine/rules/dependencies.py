"""Missing mod dependencies, dependency version mismatches and declared incompatibilities.

These rules only fire on messages written by the mod loader itself, so the
findings are confirmed: the loader refused to start because of them.
"""

from __future__ import annotations

import re

from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, Match, Rule, register
from modpack_analyzer.models import Confidence, Diagnosis, Severity, Status

# Forge / NeoForge 1.13+:
#   Mod ID: 'curios', Requested by: 'examplemod', Expected range: '[5.0,)', Actual version: '[MISSING]'
_FORGE_DEP = re.compile(
    r"Mod ID: '(?P<dep>[^']+)', Requested by: '(?P<req>[^']+)', Expected range: '(?P<range>[^']*)', "
    r"Actual version: '(?P<actual>[^']*)'"
)
# Forge / NeoForge user-facing wording: "Mod examplemod requires curios 5.0 or above"
_FORGE_REQUIRES = re.compile(r"\bMod (?P<req>[a-z][\w\-]*) requires (?P<dep>[a-z][\w\-]*) (?P<range>\S.*?)\s*$")
_CURRENTLY_MISSING = "Currently, {dep} is not installed"
_CURRENTLY_VERSION = re.compile(r"Currently, (?P<dep>[\w\-]+) is (?P<actual>(?!not installed)\S+)")
# Forge 1.12.2: MissingModsException: Mod examplemod (Example Mod) requires [baubles@[1.5.2,)]
_FORGE_112 = re.compile(r"MissingModsException: Mod (?P<req>[\w\-.]+) \([^)]*\) requires \[(?P<deps>.+)\]\s*$")
_FORGE_112_ITEM = re.compile(r"(?P<id>[\w\-.]+)(?:@(?P<range>[\[\(][^\]\)]*[\]\)]))?")

_FABRIC_TARGET = r"(?:mod '(?P<depname>[^']*)' \((?P<dep>[^)]+)\)|'(?P<depname2>[^']*)' \((?P<dep3>[^)]+)\)|(?P<dep2>[\w\-.]+))"
_FABRIC_HEAD = r"Mod '(?P<name>[^']*)' \((?P<req>[^)]+)\) (?P<reqver>\S+) "
_FABRIC_MISSING = re.compile(_FABRIC_HEAD + r"requires (?P<range>.+?) of " + _FABRIC_TARGET + r", which is missing!")
_FABRIC_WRONG = re.compile(
    _FABRIC_HEAD + r"requires (?P<range>.+?) of " + _FABRIC_TARGET + r", but only the wrong version is present: (?P<actual>[^!]+)!"
)
_FABRIC_INCOMPATIBLE = re.compile(
    _FABRIC_HEAD
    + r"is incompatible with (?P<range>.+?) of "
    + _FABRIC_TARGET
    + r", but (?:it is present|only the wrong version is present|the wrong version is present): (?P<actual>[^!]+)!"
)

PLATFORM_IDS = {"minecraft", "forge", "neoforge", "fabricloader", "fabric-loader", "quilt_loader", "java", "fml"}


def _fabric_dep(match: re.Match[str]) -> str:
    return match.group("dep") or match.group("dep3") or match.group("dep2") or "?"


def _install_steps(dep: str, requester: str, version_range: str) -> list[str]:
    wanted = f" (version {version_range})" if version_range and version_range not in ("*", "any version") else ""
    return [
        f"Install the mod '{dep}'{wanted}. Download the build made for your exact Minecraft "
        "version and mod loader.",
        f"Check the download page of '{requester}' for its exact list of required mods.",
        f"If you did not mean to install '{requester}', removing it also resolves this.",
    ]


@register
class MissingDependencyRule(Rule):
    """A mod requires another mod that is not installed."""

    rule_id = "deps.missing"
    title = "Missing required mod"
    summary = "Loader-reported missing mandatory dependencies (Forge, NeoForge, Fabric, Forge 1.12.2)."

    def _make(self, ctx: AnalysisContext, dep: str, requester: str, version_range: str, match: Match) -> Diagnosis:
        return Diagnosis(
            rule_id=self.rule_id,
            title=f"Missing required mod: {dep}",
            severity=Severity.CRITICAL,
            confidence=Confidence.HIGH,
            status=Status.CONFIRMED,
            component=dep,
            explanation=(
                f"The mod loader reports that '{requester}' needs '{dep}'"
                + (f" ({version_range})" if version_range else "")
                + ", but it is not installed. The game will not start until this is fixed."
            ),
            steps=_install_steps(dep, requester, version_range),
            evidence=[ctx.evidence_for(match)],
            related_mods=[requester],
        )

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        diagnoses: list[Diagnosis] = []
        for match in ctx.search(_FORGE_DEP, problems_only=False):
            if match.match.group("actual").upper() == "[MISSING]":
                m = match.match
                diagnoses.append(self._make(ctx, m.group("dep"), m.group("req"), m.group("range"), match))
        for match in ctx.search(_FORGE_REQUIRES, problems_only=False):
            m = match.match
            if _CURRENTLY_MISSING.format(dep=m.group("dep")) in match.entry.full_text():
                diagnoses.append(self._make(ctx, m.group("dep"), m.group("req"), m.group("range"), match))
        for match in ctx.search(_FABRIC_MISSING, problems_only=False):
            m = match.match
            dep = _fabric_dep(m)
            if dep == "java":
                continue
            diagnoses.append(self._make(ctx, dep, m.group("req"), m.group("range"), match))
        for match in ctx.search(_FORGE_112, problems_only=False):
            for item in _FORGE_112_ITEM.finditer(match.match.group("deps")):
                if not item.group("id"):
                    continue
                diag = self._make(ctx, item.group("id"), match.match.group("req"), item.group("range") or "", match)
                diag.explanation += (
                    " (Forge 1.12.2 uses the same message when an installed version is outside the "
                    "required range, so also check the version.)"
                )
                diag.confidence = Confidence.HIGH
                diagnoses.append(diag)
        return diagnoses


@register
class DependencyVersionRule(Rule):
    """An installed dependency has the wrong version, or two mods declare an incompatibility."""

    rule_id = "deps.version_mismatch"
    title = "Dependency version mismatch"
    summary = "Loader-reported wrong dependency versions and declared mod incompatibilities."

    def _mismatch(
        self, ctx: AnalysisContext, dep: str, requester: str, version_range: str, actual: str, match: Match
    ) -> Diagnosis:
        if dep in PLATFORM_IDS:
            title = f"'{requester}' was made for a different {dep} version"
            explanation = (
                f"The mod loader reports that '{requester}' requires {dep} {version_range}, but {actual} "
                "is installed. This usually means the mod file was downloaded for another Minecraft "
                "or loader version."
            )
            steps = [
                f"Download the version of '{requester}' made for your installed {dep} version ({actual}).",
                f"Or change your {dep} version to one in the range {version_range}, if the rest of "
                "the pack supports it.",
            ]
        else:
            title = f"Wrong version of {dep} (needed by {requester})"
            explanation = (
                f"The mod loader reports that '{requester}' needs '{dep}' {version_range}, but version "
                f"{actual} is installed."
            )
            steps = [
                f"Install a version of '{dep}' that matches {version_range}.",
                f"Alternatively use a version of '{requester}' that supports '{dep}' {actual}.",
                "Make sure both files are for the same Minecraft version and mod loader.",
            ]
        return Diagnosis(
            rule_id=self.rule_id,
            title=title,
            severity=Severity.CRITICAL,
            confidence=Confidence.HIGH,
            status=Status.CONFIRMED,
            component=dep if dep not in PLATFORM_IDS else requester,
            explanation=explanation,
            steps=steps,
            evidence=[ctx.evidence_for(match)],
            related_mods=[requester] if dep in PLATFORM_IDS else [requester, dep],
        )

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        diagnoses: list[Diagnosis] = []
        for match in ctx.search(_FORGE_DEP, problems_only=False):
            m = match.match
            if m.group("actual").upper() != "[MISSING]":
                diagnoses.append(self._mismatch(ctx, m.group("dep"), m.group("req"), m.group("range"), m.group("actual"), match))
        for match in ctx.search(_FORGE_REQUIRES, problems_only=False):
            m = match.match
            current = _CURRENTLY_VERSION.search(match.entry.full_text())
            if current and current.group("dep") == m.group("dep"):
                diagnoses.append(
                    self._mismatch(ctx, m.group("dep"), m.group("req"), m.group("range"), current.group("actual"), match)
                )
        for match in ctx.search(_FABRIC_WRONG, problems_only=False):
            m = match.match
            dep = _fabric_dep(m)
            if dep == "java":
                continue  # handled by java.version_mismatch
            diagnoses.append(self._mismatch(ctx, dep, m.group("req"), m.group("range"), m.group("actual").strip(), match))
        for match in ctx.search(_FABRIC_INCOMPATIBLE, problems_only=False):
            m = match.match
            dep = _fabric_dep(m)
            requester = m.group("req")
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"'{requester}' is declared incompatible with '{dep}'",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    status=Status.CONFIRMED,
                    component=f"{requester} + {dep}",
                    explanation=(
                        f"The author of '{requester}' declared that it does not work with '{dep}' "
                        f"{m.group('range')}, and version {m.group('actual').strip()} is installed. "
                        "The loader refuses to start with both."
                    ),
                    steps=[
                        f"Remove either '{requester}' or '{dep}'.",
                        f"Or install a version of '{dep}' outside the range {m.group('range')}, if one exists.",
                    ],
                    evidence=[ctx.evidence_for(match)],
                    related_mods=[requester, dep],
                )
            )
        return diagnoses
