# Test fixtures

Every file in this folder is **synthetic**. They were written by hand to
reproduce the *format* of real Minecraft logs, crash reports and JVM error
logs, so the parsers and rules can be tested without shipping anyone's real
logs.

* Mod IDs such as `examplemod`, `fictionlib`, `fictionaddon`, `synthapi`,
  `shinyhud` and `bigworlds` are fictional.
* Real names that appear (Minecraft, Forge, NeoForge, Fabric Loader, Fabric API,
  Java vendors, GPU models) are only used because the log formats contain them.
  The fixtures do **not** claim that any real mod has the problems shown.
* User names (`alice`), player names (`TestPlayer`) and paths are invented and
  exist to test redaction.

Mod jars used by tests are generated at test time with `zipfile` (see
`tests/conftest.py`), so no binary files are stored in the repository.

When contributing a new fixture, rewrite real logs so that they contain no
personal information and no third-party mod is blamed for a problem it does
not have.
