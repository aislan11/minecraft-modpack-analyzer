# Security policy

## Supported versions

Only the latest released version receives security fixes while the project
is below 1.0.

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's
private vulnerability reporting ("Security" tab, "Report a vulnerability") on
the repository. If that is not available, contact a maintainer privately and
ask for a secure channel before sending details.

Include:

* a description of the problem and its impact;
* steps or a crafted input file that reproduce it (synthetic, no personal data);
* the MCA version (`mca version`) and your OS / Python version.

You can expect an acknowledgement within 7 days. We will tell you when a fix
is released and credit you if you wish.

## What counts as a security issue

MCA processes untrusted files (logs, crash reports and mod jars). Relevant
problems include:

* code execution or file writes outside the chosen report folder caused by a
  crafted log, crash report or jar;
* HTML/script injection into `report.html`;
* personal data that is shown in reports even though redaction is enabled and
  the pattern is documented as redacted (see `docs/PRIVACY.md`);
* resource exhaustion that a small crafted file can trigger (for example a
  ZIP bomb in a jar) despite the documented limits.

A diagnosis that is simply wrong is a normal bug, not a security issue.
