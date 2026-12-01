"""Mixin application failures."""

from __future__ import annotations

import re
from collections import defaultdict

from modpack_analyzer.engine.diagnostic_engine import AnalysisContext, Rule, register
from modpack_analyzer.models import Confidence, Diagnosis, Evidence, Severity, Status
from modpack_analyzer.utils.stacktrace import guess_mod_from_mixin_config

_APPLY_FAILED = re.compile(
    r"Mixin apply (?:for mod (?P<mod>[\w\-.]+) )?failed (?P<cfg>[\w.\-]+\.json):(?P<mixin>[\w.$]+)"
    r"(?: from mod (?P<mod2>[\w\-.]+))? -> (?P<target>[\w.$/]+)"
)
_INJECTION = re.compile(
    r"Critical injection failure: (?P<what>.+?) could not find any targets matching '(?P<target>[^']+)'"
    r"(?: in (?P<cls>[\w.$/]+))?"
)
_TRANSFORMER = re.compile(
    r"(?:MixinTransformerError|MixinApplyError|InvalidMixinException|InvalidInjectionException|MixinPrepareError"
    r"|MixinTargetAlreadyLoadedException)"
)
_CONFIG_REF = re.compile(r"(?<![\w.\-])(?P<cfg>[\w\-]+(?:\.[\w\-]+)*[.\-_]mixins?(?:\.[\w\-]+)*\.json|mixins\.[\w.\-]+\.json)(?::(?P<mixin>[\w$]+))?")

_STEPS = [
    "Update the mod that owns the failing mixin to the newest version for your Minecraft version.",
    "Mixin failures are often caused by two mods changing the same game code. If the failure "
    "started after adding a mod, remove that mod and test again.",
    "Check that the mod is made for your exact Minecraft version: mixins target specific game code "
    "and break when that code changes.",
    "Look for a compatibility note on the mod's page (some mods list known conflicts).",
]


@register
class MixinFailureRule(Rule):
    """A mod's mixin could not be applied to game or mod code."""

    rule_id = "mixin.apply_failure"
    title = "Mixin failed to apply"
    summary = "Mixin apply failures, critical injection failures and mixin transformer errors."

    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        mixin_to_mod = ctx.mixin_to_mod
        configs: dict[str, dict[str, object]] = defaultdict(lambda: {"evidence": [], "targets": set(), "mod": None})

        for match in ctx.search(_APPLY_FAILED, problems_only=True):
            m = match.match
            info = configs[m.group("cfg")]
            info["evidence"].append(ctx.evidence_for(match))  # type: ignore[union-attr]
            info["targets"].add(m.group("target").replace("/", "."))  # type: ignore[union-attr]
            if m.group("mod") or m.group("mod2"):
                info["mod"] = m.group("mod") or m.group("mod2")
                info["mod_source"] = "loader"

        for match in ctx.search(_INJECTION, problems_only=True):
            cfg_match = _CONFIG_REF.search(match.text)
            key = cfg_match.group("cfg") if cfg_match else "(unknown mixin config)"
            info = configs[key]
            info["evidence"].append(ctx.evidence_for(match))  # type: ignore[union-attr]
            if match.match.group("cls"):
                info["targets"].add(match.match.group("cls").replace("/", "."))  # type: ignore[union-attr]

        if not configs:
            for match in ctx.search(_TRANSFORMER, problems_only=True, limit=20):
                if match.entry.level not in ("ERROR", "FATAL"):
                    continue
                text = match.entry.full_text()
                cfg_match = _CONFIG_REF.search(text)
                key = cfg_match.group("cfg") if cfg_match else "(unknown mixin config)"
                configs[key]["evidence"].append(ctx.evidence_for(match))  # type: ignore[union-attr]

        diagnoses: list[Diagnosis] = []
        for config, info in configs.items():
            evidence: list[Evidence] = info["evidence"]  # type: ignore[assignment]
            targets = sorted(info["targets"])  # type: ignore[arg-type]
            mod = info.get("mod")
            if mod:
                component = str(mod)
                attribution = f"The loader attributes this mixin to the mod '{mod}'."
                confidence = Confidence.HIGH
            elif config in mixin_to_mod:
                component = mixin_to_mod[config]
                attribution = f"Jar metadata shows the mixin config '{config}' belongs to the mod '{component}'."
                confidence = Confidence.HIGH
            else:
                guess = guess_mod_from_mixin_config(config)
                component = guess or config
                attribution = (
                    f"By naming convention the config '{config}' probably belongs to a mod named "
                    f"'{guess}', but this is not verified." if guess else
                    "MCA could not tell which mod owns this mixin; scan the mods folder to map it."
                )
                confidence = Confidence.MEDIUM if guess else Confidence.LOW
            target_text = f" It was trying to modify {', '.join(targets[:3])}." if targets else ""
            diagnoses.append(
                Diagnosis(
                    rule_id=self.rule_id,
                    title=f"Mixin failed to apply: {config}",
                    severity=Severity.HIGH,
                    confidence=confidence,
                    status=Status.CONFIRMED,
                    component=component,
                    explanation=(
                        "A mixin (code that a mod injects into Minecraft or into another mod) could not be "
                        f"applied.{target_text} {attribution} This usually means a version mismatch or a "
                        "conflict with another mod that changes the same code."
                    ),
                    steps=list(_STEPS),
                    evidence=evidence,
                    related_mods=[component] if confidence is Confidence.HIGH else [],
                )
            )
        return diagnoses
