"""Rule-based diagnostic engine.

The engine is deliberately simple:

1. The analyzer builds an :class:`AnalysisContext` from parsed documents.
2. Every registered :class:`Rule` inspects the context and returns zero or
   more :class:`~modpack_analyzer.models.Diagnosis` objects.
3. The engine merges duplicates, sorts by severity and confidence, and
   records (instead of raising) any internal rule failure.

To add a rule, subclass :class:`Rule`, decorate it with :func:`register` and
import its module from :mod:`modpack_analyzer.engine.rules`. See
``docs/DIAGNOSTIC_RULES.md``.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import ClassVar

from modpack_analyzer.models import (
    Diagnosis,
    Document,
    DocumentKind,
    Environment,
    ErrorGroup,
    Evidence,
    LogEntry,
    ModInfo,
    Severity,
)
from modpack_analyzer.utils.stacktrace import ExceptionInfo, parse_exceptions, root_cause

MAX_EVIDENCE_CHARS = 400
MAX_EVIDENCE_PER_DIAGNOSIS = 8


@dataclass(slots=True)
class Match:
    """A regex match inside a document line."""

    document: Document
    entry: LogEntry
    line_number: int
    text: str
    match: re.Match[str]


@dataclass(slots=True)
class FoundException:
    """An exception found in a document entry."""

    document: Document
    entry: LogEntry
    exception: ExceptionInfo
    chain: list[ExceptionInfo]


@dataclass
class AnalysisContext:
    """Everything rules may look at. Built once per analysis."""

    documents: list[Document]
    environment: Environment = field(default_factory=Environment)
    mods: list[ModInfo] = field(default_factory=list)
    jar_mods: list[ModInfo] = field(default_factory=list)
    """Mods read from jar metadata in a ``mods`` folder (empty if not scanned)."""
    mods_folder_scanned: bool = False
    findings: list[Diagnosis] = field(default_factory=list)
    """Diagnoses produced by rules that already ran (for late rules)."""
    _exceptions: list[FoundException] | None = None

    # ------------------------------------------------------------------ lookup
    @property
    def jar_to_mod(self) -> dict[str, str]:
        """Lower-case jar file name to mod ID, from jar metadata and mod lists."""
        mapping: dict[str, str] = {}
        for mod in [*self.jar_mods, *self.mods]:
            if mod.file_name:
                mapping.setdefault(mod.file_name.lower(), mod.mod_id)
        return mapping

    @property
    def mixin_to_mod(self) -> dict[str, str]:
        """Mixin config name to mod ID, from jar metadata."""
        mapping: dict[str, str] = {}
        for mod in self.jar_mods:
            for config in mod.mixin_configs:
                mapping.setdefault(config, mod.mod_id)
        return mapping

    def known_mod_ids(self) -> set[str]:
        """Every mod ID seen in any mod list or jar."""
        return {m.mod_id for m in [*self.mods, *self.jar_mods]}

    def has_crash_report(self) -> bool:
        """True if at least one crash report was parsed."""
        return any(d.kind is DocumentKind.CRASH_REPORT for d in self.documents)

    # ----------------------------------------------------------------- search
    def iter_entries(self, problems_only: bool = False) -> Iterator[tuple[Document, LogEntry]]:
        """Yield ``(document, entry)`` pairs, optionally only WARN/ERROR/FATAL."""
        for doc in self.documents:
            for entry in doc.entries:
                if problems_only and not (entry.is_problem or entry.level is None):
                    continue
                yield doc, entry

    def search(
        self,
        pattern: re.Pattern[str],
        problems_only: bool = True,
        include_extra: bool = True,
        limit: int = 200,
    ) -> list[Match]:
        """Find ``pattern`` in entry messages and (optionally) continuation lines."""
        results: list[Match] = []
        for doc, entry in self.iter_entries(problems_only=problems_only):
            candidates = [(entry.line_number, entry.message)]
            if include_extra:
                candidates.extend(
                    (entry.line_number + offset + 1, line) for offset, line in enumerate(entry.extra_lines)
                )
            for line_number, text in candidates:
                found = pattern.search(text)
                if found:
                    results.append(Match(doc, entry, line_number, text, found))
                    if len(results) >= limit:
                        return results
        return results

    def exceptions(self) -> list[FoundException]:
        """All exceptions in WARN/ERROR/FATAL entries (cached)."""
        if self._exceptions is None:
            found: list[FoundException] = []
            for doc, entry in self.iter_entries(problems_only=True):
                lines = [entry.message, *entry.extra_lines]
                parsed = parse_exceptions(lines)
                for index, exc in enumerate(parsed):
                    chain = [exc]
                    if not exc.is_cause:
                        for nxt in parsed[index + 1 :]:
                            if not nxt.is_cause:
                                break
                            chain.append(nxt)
                    found.append(FoundException(doc, entry, exc, chain))
            self._exceptions = found
        return self._exceptions

    # --------------------------------------------------------------- evidence
    @staticmethod
    def evidence(document: Document, line_number: int | None, text: str) -> Evidence:
        """Build an :class:`Evidence` with the text trimmed to a readable size."""
        text = text.strip()
        if len(text) > MAX_EVIDENCE_CHARS:
            text = text[: MAX_EVIDENCE_CHARS - 1] + "…"
        return Evidence(source=document.path, text=text, line=line_number)

    def evidence_for(self, match: Match) -> Evidence:
        """Evidence for a :class:`Match`."""
        return self.evidence(match.document, match.line_number, match.text)

    def evidence_for_exception(self, found: FoundException) -> Evidence:
        """Evidence pointing at an exception header."""
        line = found.entry.line_number + found.exception.line_index
        return self.evidence(found.document, line, found.exception.header())


class Rule(ABC):
    """Base class for diagnostic rules.

    Subclasses set :attr:`rule_id`, :attr:`title` and :attr:`summary`, and
    implement :meth:`evaluate`. Rules must only report what the evidence
    supports and must label inferences as hypotheses.
    """

    rule_id: ClassVar[str]
    title: ClassVar[str]
    summary: ClassVar[str]
    order: ClassVar[int] = 50
    """Rules with a higher order run later and can read ``ctx.findings``."""

    @abstractmethod
    def evaluate(self, ctx: AnalysisContext) -> list[Diagnosis]:
        """Return diagnoses for ``ctx`` (an empty list when nothing applies)."""


_REGISTRY: list[type[Rule]] = []


def register(rule_class: type[Rule]) -> type[Rule]:
    """Class decorator adding a rule to the default registry."""
    if rule_class not in _REGISTRY:
        _REGISTRY.append(rule_class)
    return rule_class


def registered_rules() -> list[type[Rule]]:
    """All registered rule classes, ordered by :attr:`Rule.order`."""
    import modpack_analyzer.engine.rules  # noqa: F401  (registers built-in rules)

    return sorted(_REGISTRY, key=lambda r: (r.order, r.rule_id))


def _dedupe_evidence(items: list[Evidence]) -> list[Evidence]:
    seen: set[str] = set()
    unique: list[Evidence] = []
    for item in items:
        key = item.text
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique[:MAX_EVIDENCE_PER_DIAGNOSIS]


class DiagnosticEngine:
    """Runs rules against a context and returns sorted, merged diagnoses."""

    def __init__(self, rules: list[Rule] | None = None) -> None:
        self.rules = rules if rules is not None else [cls() for cls in registered_rules()]

    def run(self, ctx: AnalysisContext) -> tuple[list[Diagnosis], list[str]]:
        """Evaluate every rule.

        Returns:
            The diagnoses (most important first) and notes about rules that
            failed internally. A failing rule never aborts the analysis.
        """
        notes: list[str] = []
        merged: dict[tuple[str, str, str], Diagnosis] = {}
        for rule in sorted(self.rules, key=lambda r: (r.order, r.rule_id)):
            try:
                produced = rule.evaluate(ctx)
            except Exception as exc:  # noqa: BLE001 - one bad rule must not break the report
                notes.append(f"Rule '{rule.rule_id}' failed internally ({type(exc).__name__}: {exc}).")
                continue
            for diagnosis in produced:
                key = (diagnosis.rule_id, diagnosis.component.lower(), diagnosis.title)
                if key in merged:
                    existing = merged[key]
                    existing.evidence.extend(diagnosis.evidence)
                    for mod in diagnosis.related_mods:
                        if mod not in existing.related_mods:
                            existing.related_mods.append(mod)
                else:
                    merged[key] = diagnosis
                    ctx.findings.append(diagnosis)
        diagnoses = list(merged.values())
        for diagnosis in diagnoses:
            diagnosis.evidence = _dedupe_evidence(diagnosis.evidence)
        diagnoses.sort(key=Diagnosis.sort_key)
        return diagnoses, notes


# ---------------------------------------------------------------- summaries
_HEX = re.compile(r"\b(?:0x)?[0-9a-fA-F]{8,}\b")
_NUM = re.compile(r"\d+")
_QUOTED_PATH = re.compile(r"[A-Za-z]:[\\/][^\s'\"]+|/[^\s'\"]+/[^\s'\"]+")
_SPACE = re.compile(r"\s+")


def normalise_message(message: str) -> str:
    """Collapse numbers, hashes and paths so similar messages group together."""
    text = _QUOTED_PATH.sub("<path>", message)
    text = _HEX.sub("<hex>", text)
    text = _NUM.sub("#", text)
    text = _SPACE.sub(" ", text).strip()
    return text[:200]


def group_errors(ctx: AnalysisContext, min_level: str = "WARN", limit: int = 30) -> list[ErrorGroup]:
    """Group repeated WARN/ERROR/FATAL records by normalised message."""
    levels = {"WARN": 1, "ERROR": 2, "FATAL": 3}
    threshold = levels[min_level]
    groups: dict[tuple[str, str], ErrorGroup] = {}
    for doc, entry in ctx.iter_entries(problems_only=True):
        if entry.level is None or levels.get(entry.level, 0) < threshold:
            continue
        signature = normalise_message(entry.message)
        if not signature:
            continue
        key = (entry.level, signature)
        group = groups.get(key)
        if group is None:
            groups[key] = ErrorGroup(
                signature=signature,
                count=1,
                level=entry.level,
                first_line=entry.line_number,
                source=doc.path,
                example=entry.message.strip()[:MAX_EVIDENCE_CHARS],
            )
        else:
            group.count += 1
    ordered = sorted(groups.values(), key=lambda g: (-levels[g.level], -g.count, g.first_line))
    return ordered[:limit]


def find_root_causes(ctx: AnalysisContext, limit: int = 5) -> list[Evidence]:
    """Deepest ``Caused by`` of each fatal/error exception chain.

    Crash reports are considered first because they describe the crash that
    actually stopped the game.
    """
    results: list[Evidence] = []
    seen: set[str] = set()
    ordered = sorted(
        ctx.exceptions(),
        key=lambda f: (
            0 if f.document.kind is DocumentKind.CRASH_REPORT else 1,
            0 if f.entry.level == "FATAL" else 1,
        ),
    )
    for found in ordered:
        if found.exception.is_cause or found.entry.level not in ("ERROR", "FATAL"):
            continue
        cause = root_cause(found.chain) or found.exception
        header = cause.header()
        if header in seen:
            continue
        seen.add(header)
        first_frame = next((f for f in cause.frames if not f.is_platform), None) or (
            cause.frames[0] if cause.frames else None
        )
        text = header if first_frame is None else f"{header}\n    {first_frame.raw}"
        line = found.entry.line_number + cause.line_index
        results.append(AnalysisContext.evidence(found.document, line, text))
        if len(results) >= limit:
            break
    return results


def severity_at_least(diagnoses: list[Diagnosis], severity: Severity) -> bool:
    """True if any diagnosis is at least as severe as ``severity``."""
    return any(d.severity.rank <= severity.rank for d in diagnoses)
