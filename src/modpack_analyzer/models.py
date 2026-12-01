"""Core data structures shared by parsers, the diagnostic engine and reports.

Everything here is a plain dataclass so results can be serialised to JSON
without custom encoders (see :meth:`AnalysisResult.to_dict`).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    """How serious a diagnosis is for the player."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "informational"

    @property
    def rank(self) -> int:
        """Sort key: lower is more severe."""
        return _SEVERITY_ORDER[self]


_SEVERITY_ORDER = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}


class Confidence(str, Enum):
    """How strongly the evidence supports the diagnosis."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def rank(self) -> int:
        """Sort key: lower is more confident."""
        return {"high": 0, "medium": 1, "low": 2}[self.value]


class Status(str, Enum):
    """Whether a diagnosis is stated directly by the log or inferred."""

    CONFIRMED = "confirmed"
    """The game, loader or JVM explicitly reported this problem."""

    HYPOTHESIS = "hypothesis"
    """MCA inferred this from indirect evidence; it may be wrong."""


class DocumentKind(str, Enum):
    """Type of input file that was parsed."""

    LATEST_LOG = "latest_log"
    DEBUG_LOG = "debug_log"
    CRASH_REPORT = "crash_report"
    JVM_CRASH = "jvm_crash"
    LAUNCHER_LOG = "launcher_log"
    UNKNOWN = "unknown"


class Loader(str, Enum):
    """Detected mod loader."""

    FORGE = "forge"
    NEOFORGE = "neoforge"
    FABRIC = "fabric"
    QUILT = "quilt"
    VANILLA = "vanilla"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class LogEntry:
    """One logical log record: a header line plus any continuation lines.

    Continuation lines (stack frames, ``Caused by:`` lines, indented mod lists)
    are kept in :attr:`extra_lines` in the order they appeared.
    """

    line_number: int
    message: str
    level: str | None = None
    timestamp: str | None = None
    thread: str | None = None
    logger: str | None = None
    extra_lines: list[str] = field(default_factory=list)
    extra_truncated: int = 0

    @property
    def is_problem(self) -> bool:
        """True for WARN, ERROR and FATAL records."""
        return self.level in ("WARN", "ERROR", "FATAL")

    def full_text(self) -> str:
        """Header message followed by its continuation lines."""
        if not self.extra_lines:
            return self.message
        return self.message + "\n" + "\n".join(self.extra_lines)


@dataclass(slots=True)
class Environment:
    """What MCA could learn about the game installation.

    Every field is optional because logs differ a lot between versions and
    loaders. ``None`` always means "not found", never a guess.
    """

    minecraft_version: str | None = None
    loader: Loader = Loader.UNKNOWN
    loader_version: str | None = None
    java_version: str | None = None
    java_vendor: str | None = None
    operating_system: str | None = None
    allocated_memory_mb: int | None = None
    gpu: str | None = None
    opengl_version: str | None = None
    mod_count: int | None = None
    sources: dict[str, str] = field(default_factory=dict)
    """Maps a field name to the file it was read from."""

    def merge(self, other: Environment, source: str) -> None:
        """Fill unset fields from ``other``; existing values win."""
        for name in (
            "minecraft_version",
            "loader_version",
            "java_version",
            "java_vendor",
            "operating_system",
            "allocated_memory_mb",
            "gpu",
            "opengl_version",
            "mod_count",
        ):
            if getattr(self, name) is None and getattr(other, name) is not None:
                setattr(self, name, getattr(other, name))
                self.sources[name] = other.sources.get(name, source)
        if self.loader is Loader.UNKNOWN and other.loader is not Loader.UNKNOWN:
            self.loader = other.loader
            self.sources["loader"] = other.sources.get("loader", source)

    @property
    def java_major(self) -> int | None:
        """Java feature release (8, 17, 21...) parsed from :attr:`java_version`."""
        from modpack_analyzer.utils.detection import java_major_version

        return java_major_version(self.java_version)


@dataclass(slots=True)
class ModInfo:
    """A mod as seen in a mod list, jar metadata or a log line."""

    mod_id: str
    version: str | None = None
    name: str | None = None
    file_name: str | None = None
    source: str = "unknown"
    """Where this record came from, e.g. ``"crash_report"`` or ``"jar_metadata"``."""
    mixin_configs: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    load_state: str | None = None
    """Loader-reported state, e.g. Forge 1.12.2's ``LCHIE`` (``E`` = errored)."""


@dataclass(slots=True)
class Evidence:
    """A short excerpt from an input file that supports a diagnosis."""

    source: str
    """File name (never a full path, to protect privacy)."""
    text: str
    line: int | None = None


@dataclass(slots=True)
class Diagnosis:
    """A single finding produced by a diagnostic rule."""

    rule_id: str
    title: str
    severity: Severity
    confidence: Confidence
    status: Status
    component: str
    """The thing suspected to be involved: a mod ID, ``"Java"``, ``"GPU driver"``..."""
    explanation: str
    steps: list[str]
    evidence: list[Evidence] = field(default_factory=list)
    related_mods: list[str] = field(default_factory=list)

    def sort_key(self) -> tuple[int, int, int, str]:
        """Most severe, then most confident, confirmed before hypotheses."""
        return (
            self.severity.rank,
            self.confidence.rank,
            0 if self.status is Status.CONFIRMED else 1,
            self.rule_id,
        )


@dataclass(slots=True)
class Document:
    """A parsed input file."""

    path: str
    """Display name of the file (relative or base name, not a full path)."""
    kind: DocumentKind
    entries: list[LogEntry] = field(default_factory=list)
    environment: Environment = field(default_factory=Environment)
    mods: list[ModInfo] = field(default_factory=list)
    total_lines: int = 0
    level_counts: dict[str, int] = field(default_factory=dict)
    truncated: bool = False
    notes: list[str] = field(default_factory=list)
    crash_description: str | None = None
    crash_exception: list[str] = field(default_factory=list)
    """Exception header and stack lines of a crash report, in order."""
    suspected_mods_text: str | None = None
    """Raw value of the loader's own "Suspected Mods" line, if present."""
    player_names: set[str] = field(default_factory=set)
    """Player names seen in the file; used only for redaction, never reported."""


@dataclass(slots=True)
class ErrorGroup:
    """Several log records that share the same normalised message."""

    signature: str
    count: int
    level: str
    first_line: int
    source: str
    example: str


@dataclass(slots=True)
class AnalysisResult:
    """Everything produced by one ``mca analyze`` run."""

    tool_version: str
    analyzed_at: str
    inputs: list[str]
    environment: Environment
    documents: list[Document]
    diagnoses: list[Diagnosis]
    mods: list[ModInfo]
    error_groups: list[ErrorGroup]
    root_causes: list[Evidence]
    counts: dict[str, int]
    notes: list[str] = field(default_factory=list)
    redacted: bool = True
    references: list[dict[str, Any]] = field(default_factory=list)
    """Non-platform components referenced by error stack traces:
    ``{"component", "kind", "count"}``, most referenced first."""

    def to_dict(self) -> dict[str, Any]:
        """JSON-friendly representation (enums become strings)."""
        return _jsonable(
            {
                "schema_version": 1,
                "tool_version": self.tool_version,
                "analyzed_at": self.analyzed_at,
                "redacted": self.redacted,
                "inputs": self.inputs,
                "environment": asdict(self.environment),
                "counts": self.counts,
                "diagnoses": [asdict(d) for d in self.diagnoses],
                "root_causes": [asdict(e) for e in self.root_causes],
                "error_groups": [asdict(g) for g in self.error_groups],
                "stack_trace_references": self.references,
                "mods": [asdict(m) for m in self.mods],
                "documents": [
                    {
                        "path": d.path,
                        "kind": d.kind,
                        "total_lines": d.total_lines,
                        "level_counts": d.level_counts,
                        "truncated": d.truncated,
                        "notes": d.notes,
                    }
                    for d in self.documents
                ],
                "notes": self.notes,
            }
        )


def _jsonable(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    return value
