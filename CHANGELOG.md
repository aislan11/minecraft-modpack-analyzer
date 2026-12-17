# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Detect explicit server tick watchdog timeouts without assigning the cause to a mod.

### Fixed

- Check every dependency version in an expanded Forge / NeoForge error block.
- Make it clear in the browser summary when the log confirms multiple critical issues.

## [0.1.1] - 2026-12-01

### Fixed

- The `modpack_analyzer.reports` package was missing from the 0.1.0 source tree
  (a `.gitignore` pattern for generated report folders also matched it), so
  installing from GitHub failed. The 0.1.0 tag never produced a release.

### Changed

- GitHub Actions updated to versions that run on Node.js 24.

## [0.1.0] - 2026-12-01

First public release.

### Added

- Streaming parser for `latest.log` / `debug.log` / rotated `.log.gz` files
  (Forge 1.12.2, Forge/NeoForge 1.13+, Fabric, vanilla and server formats).
- Crash report parser: description, exception chain, "Suspected Mods", system
  details and mod lists in Forge 1.12.2, Forge/NeoForge, Fabric and Quilt
  formats.
- JVM `hs_err_pid*.log` parsing for native and driver crashes.
- Mod metadata reader for `fabric.mod.json`, `quilt.mod.json`, `mods.toml`,
  `neoforge.mods.toml`, `mcmod.info` and `MANIFEST.MF` (no extraction, no
  execution).
- Browser app (`webapp/`): a single HTML page with a JavaScript port of the
  engine, Portuguese interface and verdict card; files are analysed locally.
  The port is checked against the Python engine (`webapp/parity_test.mjs`).
- Diagnostic engine with 17 rules: missing textures/models and texture atlas
  failures, out of memory, Java version mismatch,
  missing dependencies, dependency version mismatch and declared
  incompatibilities, duplicate mods, mixin failures, `ClassNotFoundException`,
  `NoClassDefFoundError`, `NoSuchMethodError` and related linkage errors, mod
  loading failures, GPU driver problems, rendering errors, datapack errors,
  registry conflicts, stack-trace suspects and an unclassified-crash fallback.
- Repeated-message grouping and root-exception extraction.
- HTML, Markdown and JSON reports with redaction of personal data by default
  (home-directory paths on Windows/Linux/macOS, player names, launcher
  secrets, JVM environment user variables, e-mails, server addresses).
- Dark, single-file HTML report with section navigation, a CSS-only
  severity/status filter and collapsible findings (no JavaScript, no external
  resources).
- Java version detection from ModLauncher 8/9/10 lines, Forge 1.12.2
  "Java is" lines, crash reports, Fabric/Quilt mod lists and JVM error logs.
- `mca analyze`, `mca rules` and `mca version` commands.
- Documentation in English and Brazilian Portuguese; GitHub Actions workflow
  testing Python 3.11-3.13 on Windows, macOS and Linux.
