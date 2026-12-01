# Privacy

## What MCA does with your files

* Everything runs on your computer. MCA contains no networking code: it does
  not upload logs, check for updates or send telemetry.
* It only reads the files you point it at (and, for a game folder, the
  `logs`, `crash-reports` and `mods` folders and `hs_err_pid*.log` files).
* It never executes anything from a modpack. Jar files are opened as ZIP
  archives to read small metadata files only; nothing is extracted to disk.
* Reports are written only to the output folder you choose (default
  `./mca-report`).

## What is redacted in reports

By default (`--no-redact` turns this off) MCA replaces:

| Data | Example | Becomes |
| --- | --- | --- |
| User name in Windows/macOS/Linux home paths | `C:\Users\alice\...`, `/home/alice/...` | `C:\Users\<user>\...` |
| Player name from "Setting user:" and `--username` launcher arguments | `TestPlayer` | `<player>` |
| Launcher secrets | `--accessToken`, `--uuid`, `--xuid`, `--clientId`, `token:...` | `<redacted>` |
| E-mail addresses | `someone@example.com` | `<email>` |
| Server addresses with a port, "Connecting to ..." | `203.0.113.5:25565` | `<server-address>` |

Report file lists use paths relative to the analysed folder, not absolute
paths.

## Limits of redaction

Redaction is best-effort pattern matching. It cannot know every place a mod
might print personal data (for example a world name, a chat message, a
custom path outside your home folder, or another player's name). **Read a
report before posting it publicly.** If you find personal data that MCA should
have removed, please open an issue describing the *pattern* (not your actual
data).

## Test fixtures

All logs in `tests/fixtures` are synthetic. Please never contribute a real
log without removing personal information first.
