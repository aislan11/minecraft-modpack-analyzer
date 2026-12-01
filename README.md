# Minecraft Modpack Analyzer (MCA)

*Leia em português: [README.pt-BR.md](README.pt-BR.md)*

MCA reads Minecraft logs and crash reports and explains **why** a modded game
crashed: missing dependencies, wrong Java version, out-of-memory errors, mixin
failures, duplicate mods, graphics driver crashes and more. It points at the
mods involved **only when the logs contain evidence**, and says clearly when a
finding is a guess.

* Works with **Forge, NeoForge, Fabric** and (partly) **Quilt**, from Minecraft
  1.12.2 to 1.21.x.
* Runs **completely offline**. Nothing is uploaded. No telemetry.
* Produces **HTML, Markdown and JSON** reports you can share, with user names,
  player names and tokens **redacted by default**.
* Pure Python standard library: **no third-party dependencies**.

> Status: first public release (0.1.0, alpha). The diagnostic rules are
> pattern-based and cover common failures; see
> [docs/DIAGNOSTIC_RULES.md](docs/DIAGNOSTIC_RULES.md) for exactly what is detected
> and [Limitations](#limitations) for what is not.

## Example

```text
$ mca analyze tests/fixtures/forge_1201_oom_crash.txt
  > Analysing forge_1201_oom_crash.txt (locally, nothing is uploaded)
  > Reading forge_1201_oom_crash.txt
  > Running diagnostic rules

Detected environment
  Minecraft          1.20.1
  Mod loader         Forge 47.3.0
  Java               17.0.12 (Eclipse Adoptium)
  Operating system   Windows 10 (amd64) version 10.0
  Max memory (-Xmx)  2048 MiB
  Mods               4
  GPU                NVIDIA GeForce GTX 1660 (OpenGL 4.6.0 NVIDIA 560.94)

Scanned  1 file(s), 45 lines: 1 fatal, 0 errors, 0 warnings

Most likely causes (1 finding(s))
 1. [CRITICAL] The game ran out of memory
      confidence high, confirmed, component: Java heap memory
      Java reported an OutOfMemoryError (Java heap space). The game needed more memory than the
      maximum it was allowed to use, so it crashed or froze.
      Next steps:
      - Increase the maximum memory given to the game in your launcher (the -Xmx setting). Large
        modpacks commonly need 6-8 GB; small ones 3-4 GB.
      ...

Reports written
  mca-report/report.html
  mca-report/report.md
  mca-report/report.json
```

(This is real output for one of the synthetic test fixtures, slightly shortened.)

## Use it without installing anything

**Open the app: https://aislan11.github.io/minecraft-modpack-analyzer/**

Drop your instance folder (or a `latest.log`, crash report or `hs_err_pid`
file) on the page and it shows the most likely culprit (mod, Java, memory,
texture, driver...) instantly. The interface is in Portuguese. Everything runs
in your browser: files are never uploaded, and `.jar` files are only opened to
read their metadata.

Offline: download `MCA-Analisador.html` from the
[latest release](https://github.com/aislan11/minecraft-modpack-analyzer/releases/latest)
and double-click it. It is the whole app in one file.

The page runs a JavaScript port of the same rules (`webapp/`). It is checked
against the Python engine on every change (`python webapp/parity_cases.py`
then `node webapp/parity_test.mjs`); build it locally with
`python webapp/build.py` (output `webapp/dist/index.html`).

## Installation

MCA needs **Python 3.11 or newer**. It is not published on PyPI yet, so
install it from GitHub. With [pipx](https://pipx.pypa.io/) (recommended, keeps
it isolated from other Python tools):

```bash
pipx install git+https://github.com/aislan11/minecraft-modpack-analyzer.git
```

Or with pip (Git must be installed):

```bash
python -m pip install git+https://github.com/aislan11/minecraft-modpack-analyzer.git
```

Or from a local copy:

```bash
git clone https://github.com/aislan11/minecraft-modpack-analyzer.git
cd minecraft-modpack-analyzer
python -m pip install .
```

On Windows, if `python` is not found, use `py -3` instead. If the `mca`
command is not found after installing, run `python -m modpack_analyzer` with
the same arguments, or `pipx ensurepath` when using pipx.

You can also run it without installing, from the repository folder:

```bash
python -m pip install -e .   # editable install for development
python -m modpack_analyzer --help
```

## Usage

```bash
mca analyze ./latest.log                          # one log file
mca analyze ./crash-reports/                      # newest 3 crash reports
mca analyze ./crash-reports/ --all-crash-reports  # every crash report
mca analyze ~/.minecraft --format html            # whole game folder, HTML only
mca analyze ./latest.log --output ./reports/      # choose the report folder
mca analyze ./latest.log --no-report              # console summary only
mca rules                                         # list diagnostic rules
mca version
```

What you can pass to `mca analyze`:

| Input | What MCA reads |
| --- | --- |
| `latest.log`, `debug.log`, rotated `*.log.gz` | the log |
| `crash-*.txt` | the crash report |
| `hs_err_pid*.log` | the JVM fatal error log (native crashes, driver crashes) |
| `crash-reports/` folder | the newest crash reports |
| `mods/` folder | mod metadata only (duplicates, mixin owners) |
| game or launcher instance folder (`.minecraft`, a Prism/MultiMC/CurseForge instance) | `logs/latest.log`, newest crash reports, newest `hs_err_pid*.log`, and the `mods/` folder |
| any other folder (for example logs someone sent you) | up to 20 `*.log`, `*.txt` and `*.log.gz` files directly inside it |

Options:

| Option | Meaning |
| --- | --- |
| `-f`, `--format` | `html`, `md`, `json` or `all` (default `all`); repeat or comma-separate |
| `-o`, `--output` | report folder (default `./mca-report`) |
| `--no-report` | print the summary, write no files |
| `--no-redact` | keep paths, user and player names in reports (do not share those reports) |
| `--all-crash-reports` | read every crash report instead of the newest 3 |
| `--no-mods-scan` | do not open jars in the `mods` folder |
| `--max-size MiB` | read at most this much of each log (default 256; larger files are read from the end) |
| `--top N` | number of findings shown in the console |
| `-q`, `--quiet` / `--no-color` | less output / plain text |

Exit codes: `0` analysis finished (even if problems were found), `2` bad input
or usage, `1` internal error.

### Where are my logs?

* Vanilla launcher: `.minecraft/logs/latest.log` and `.minecraft/crash-reports/`
  (Windows: `%APPDATA%\.minecraft`, macOS: `~/Library/Application Support/minecraft`,
  Linux: `~/.minecraft`).
* Prism Launcher / MultiMC: `instances/<name>/.minecraft/` (or `minecraft/`).
* CurseForge app: `curseforge/minecraft/Instances/<name>/`.
* JVM native crash logs (`hs_err_pid*.log`) are written to the game folder.

Passing the instance folder is usually the easiest option.

## How to read a report

Open `report.html` in any browser. It is a single dark-themed page with a
navigation bar, a severity/status filter for findings (no JavaScript, works
offline), the environment on the side, and collapsible findings with their
evidence. `report.md` has the same content for GitHub issues or Discord, and
`report.json` is for tools.

Each finding has:

* **Severity**: `critical`, `high`, `medium`, `low` or `informational`.
* **Confidence**: how strongly the evidence supports it (`high`, `medium`, `low`).
* **Status**: `confirmed` when the game, loader or Java stated the problem
  directly; `hypothesis` when MCA inferred it.
* **Suspected component**: a mod ID, Java, the GPU driver, etc.
* **Evidence**: the exact log lines (with file and line number).
* **Recommended steps**: what to try, in order.

A mod that appears in a stack trace is **not automatically guilty**: it was
running when the crash happened, and might have received bad data from
something else. MCA words such findings as hypotheses.

## Privacy

MCA processes files locally, never opens network connections and never
executes files from the modpack. Jars are opened only as ZIP archives to read
small metadata files (`fabric.mod.json`, `mods.toml`, ...); nothing is
extracted. Reports redact home-directory user names, player names, session
tokens, UUID arguments, e-mail addresses and server addresses by default.
Redaction is best-effort: **always look at a report before posting it
publicly**. Details: [docs/PRIVACY.md](docs/PRIVACY.md).

## Limitations

* Detection is pattern-based. Messages that change wording between loader
  versions may not be recognised; unknown crashes fall back to a generic
  finding that shows the root exception.
* Quilt support is partial (environment and crash-report mod lists; Quilt's own
  dependency error wording is not specifically parsed).
* Minecraft's Java requirements are only checked for 1.12–1.21.x; newer
  versions are not guessed.
* Mixin configs are mapped to mods exactly only when the `mods` folder is
  scanned; otherwise the owner is guessed from the config name and marked as
  unverified.
* Bedrock Edition logs are not supported.
* Translated (non-English) log messages from mods are not recognised.

## Contributing

Bug reports with anonymised logs, new rules and fixes are welcome. Read
[CONTRIBUTING.md](CONTRIBUTING.md) first; security issues go through
[SECURITY.md](SECURITY.md). Everyone is expected to follow the
[Code of Conduct](CODE_OF_CONDUCT.md).

Developer quick start:

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

Architecture overview: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Versioning

MCA follows [Semantic Versioning](https://semver.org/). Before 1.0.0, minor
versions may change the CLI or the JSON report; every change is listed in
[CHANGELOG.md](CHANGELOG.md). The JSON report carries its own
`schema_version`.

## License

[MIT](LICENSE). Minecraft is a trademark of Mojang Synergies AB; this project
is not affiliated with Mojang, Microsoft, or any mod loader project.
