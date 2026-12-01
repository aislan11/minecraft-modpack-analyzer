# Contributing to Minecraft Modpack Analyzer

Thanks for helping! Contributions in English or Brazilian Portuguese are welcome.

## Reporting a wrong or missing diagnosis

This is the most valuable contribution. Open an issue and include:

1. What MCA reported (copy the console output or attach `report.md`).
2. What the real cause turned out to be, if you know it.
3. Minecraft version, mod loader and version, and Java version.
4. The **relevant part** of the log or crash report.

Before attaching a log:

* Keep redaction on (the default) and review the text anyway.
* Remove anything personal that MCA missed (world names, chat, other players).
* Prefer a short excerpt around the error over a full log.

Please do not post logs that contain other people's data.

## Reporting a bug in MCA itself

Include the command you ran, the full error output, your OS and Python
version (`mca version`). If MCA printed "unexpected internal error", that is
always a bug.

Security problems: see [SECURITY.md](SECURITY.md) instead of opening a public issue.

## Development setup

```bash
git clone https://github.com/aislan11/minecraft-modpack-analyzer.git
cd minecraft-modpack-analyzer
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m pytest
```

Python 3.11+ is required. MCA must keep working with **no runtime
dependencies**; dev tools (pytest) are fine.

## Adding or changing a rule

Read [docs/DIAGNOSTIC_RULES.md](docs/DIAGNOSTIC_RULES.md) and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). In short:

* Base every pattern on real message wording you have seen, and say in the
  pull request which loader/version prints it.
* Add a **synthetic** fixture or inline log (fictional mod IDs, no personal
  data) and tests for a positive and a negative case.
* Use `Status.CONFIRMED` only when the log states the problem itself.
* Never blame a real mod in fixtures, docs or tests.
* Keep explanations in plain language and steps actionable.

## Pull requests

* One topic per pull request; describe what changed and why.
* `python -m pytest` must pass on Python 3.11+ (CI runs Windows, macOS and Linux).
* Add a line to the "Unreleased" section of [CHANGELOG.md](CHANGELOG.md).
* Use type hints and docstrings for public functions.

## Versioning and releases

MCA uses [Semantic Versioning](https://semver.org/). The version lives in
`pyproject.toml` and `src/modpack_analyzer/__init__.py` (keep them equal). To
release: move "Unreleased" entries in the changelog under the new version,
bump both version strings, tag `vX.Y.Z`.

## Code of conduct

Participation is governed by the [Code of Conduct](CODE_OF_CONDUCT.md).
