# Architecture

MCA is a small pipeline with no third-party dependencies.

```
 path ──► discover_inputs ──► parse_document (per file) ──► AnalysisContext ──► DiagnosticEngine ──► AnalysisResult ──► reports
          (analyzer.py)        (parser/*)                    (+ jar metadata)     (engine/rules/*)      (redacted)          (reports/*)
```

## Modules

| Module | Responsibility |
| --- | --- |
| `models.py` | Dataclasses shared everywhere: `LogEntry`, `Document`, `Environment`, `ModInfo`, `Evidence`, `Diagnosis`, `AnalysisResult`, and the `Severity` / `Confidence` / `Status` enums. |
| `parser/__init__.py` | Safe file reading (binary detection, gzip, size limit that keeps the *end* of huge logs) and dispatch by detected file type. Also parses JVM `hs_err_pid*.log` files. |
| `parser/latest_log.py` | Streaming log4j parser. A header line starts a `LogEntry`; following lines (stack frames, `Caused by`, indented lists) become its continuation lines. INFO records beyond a limit are counted but not kept, so memory stays bounded. |
| `parser/crash_report.py` | Crash report parser: description, exception block, "Suspected Mods", system details and every mod-list format (Forge 1.12.2 table, Forge/NeoForge 1.13+ rows, Fabric section, Quilt table). |
| `parser/mod_list.py` | Reads `fabric.mod.json`, `quilt.mod.json`, `mods.toml`, `neoforge.mods.toml`, `mcmod.info` and `MANIFEST.MF` from jars without extracting or executing anything. |
| `utils/detection.py` | File-type detection, environment extraction (Minecraft/loader/Java/OS/memory/GPU), Java version helpers. |
| `utils/stacktrace.py` | Stack frame and exception-chain parsing, platform filtering and suspect counting. |
| `utils/privacy.py` | `Redactor`: removes user names in paths, player names, tokens, e-mails, server addresses. |
| `engine/diagnostic_engine.py` | `AnalysisContext` (search helpers, cached exception chains, evidence builders), `Rule` base class and registry, `DiagnosticEngine`, repeated-error grouping and root-cause extraction. |
| `engine/rules/*.py` | The built-in rules (see `DIAGNOSTIC_RULES.md`). |
| `analyzer.py` | Input discovery for files and folders, environment/mod merging, running the engine, redaction. |
| `reports/*.py` | JSON, Markdown and self-contained HTML renderers. |
| `cli.py` | `mca analyze`, `mca rules`, `mca version`. |

## Design decisions

* **Standard library only.** Players install this on random machines; every
  dependency is a support burden. `tomllib` (Python 3.11+) covers TOML.
* **Rules are plain classes with regexes.** They are easy to read, review and
  test. A rule failing internally is reported as a note; it never aborts the
  analysis.
* **Evidence first.** Every diagnosis carries the lines that triggered it.
  Mods are attributed only through module paths, jar names, mixin configs,
  loader messages or jar metadata, never by guessing from package names.
* **Confirmed vs hypothesis.** A rule marks a finding `confirmed` only when a
  loader/JVM message states the problem. Inferences (version mismatch behind a
  `NoSuchMethodError`, a mod in a stack trace) are hypotheses.
* **Late rules.** Rules have an `order`; crash-level rules run last and can see
  what earlier rules found (the unclassified-crash fallback only fires when
  nothing else explained the crash).
* **Bounded memory.** Logs are streamed line by line; very large files are read
  from the end, where the crash usually is; continuation blocks and retained
  records are capped, and the caps are reported as notes.
* **Privacy by default.** Redaction is applied to every free-text field before
  rendering. Report file names never contain absolute paths.
* **Untrusted input.** Log content is escaped in HTML, jars are read with size
  limits, nothing is extracted to disk and no network access exists in the code.

## Extending

* New rule: see "Adding a rule" in `DIAGNOSTIC_RULES.md`.
* New input format: add a parser that returns a `Document`, teach
  `utils/detection.detect_document_kind` to recognise it and dispatch to it in
  `parser/__init__.parse_document`.
* New report format: add a renderer taking an `AnalysisResult` and register it
  in `reports/__init__.FORMATS`.
