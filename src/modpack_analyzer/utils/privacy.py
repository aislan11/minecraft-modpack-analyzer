"""Redaction of personal information before anything is written to a report.

MCA never sends data anywhere, but reports are often pasted into Discord,
GitHub issues or forums. Redaction removes the most common identifying
details found in Minecraft logs:

* user names inside home-directory paths (Windows, macOS, Linux);
* the player name (from "Setting user:" lines and launcher arguments);
* session tokens, UUIDs and client IDs passed as launcher arguments;
* e-mail addresses;
* IPv4 addresses that include a port (server addresses).

Redaction is a best-effort filter, not a guarantee. See ``docs/PRIVACY.md``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

USER_PLACEHOLDER = "<user>"
PLAYER_PLACEHOLDER = "<player>"
SECRET_PLACEHOLDER = "<redacted>"

_WINDOWS_HOME = re.compile(r"(?i)\b([A-Z]:[\\/]+(?:Users|Documents and Settings)[\\/]+)([^\\/:*?\"<>|\r\n]+)")
_UNIX_HOME = re.compile(r"(/home/|/Users/|/var/home/)([^/\s:\"']+)")
_ESCAPED_WINDOWS_HOME = re.compile(r"(?i)\b([A-Z]:(?:\\\\)+(?:Users)(?:\\\\)+)([^\\/:*?\"<>|\r\n]+)")
_SECRET_ARGS = re.compile(
    r"(?i)(--(?:accessToken|uuid|xuid|clientId|session)[,=\s]+)([^\s,\]]+)"
)
_SESSION_TOKEN = re.compile(r"(?i)(token:)([A-Za-z0-9._\-]{8,})(:[0-9a-f]{32})?")
# Environment variables printed by JVM hs_err logs ("USERNAME=alice", "HOME=/home/alice").
_ENV_USER = re.compile(r"(?im)^(\s*(?:USERNAME|USER|LOGNAME|USERDOMAIN|COMPUTERNAME|HOSTNAME)\s*=\s*)(\S.*)$")
_USER_PROPERTY = re.compile(r"(?i)(user\.name\s*[=:]\s*)(\S+)")
_EMAIL =re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_IP_WITH_PORT = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}:\d{2,5}\b")
_CONNECTING_TO = re.compile(r"(Connecting to )([^\s,]+)(, ?\d+)?")


class Redactor:
    """Applies privacy filters to text.

    Args:
        enabled: When ``False`` :meth:`redact` returns text unchanged.
        player_names: Names to replace with ``<player>``. Names shorter
            than three characters are ignored to avoid mangling normal text.
    """

    def __init__(self, enabled: bool = True, player_names: Iterable[str] = ()) -> None:
        self.enabled = enabled
        names = sorted({n for n in player_names if len(n) >= 3}, key=len, reverse=True)
        self._player_re = (
            re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(n) for n in names) + r")(?![A-Za-z0-9_])")
            if names
            else None
        )

    def redact(self, text: str) -> str:
        """Return ``text`` with personal details replaced by placeholders."""
        if not self.enabled or not text:
            return text
        text = _WINDOWS_HOME.sub(lambda m: m.group(1) + USER_PLACEHOLDER, text)
        text = _ESCAPED_WINDOWS_HOME.sub(lambda m: m.group(1) + USER_PLACEHOLDER, text)
        text = _UNIX_HOME.sub(lambda m: m.group(1) + USER_PLACEHOLDER, text)
        text = _SECRET_ARGS.sub(lambda m: m.group(1) + SECRET_PLACEHOLDER, text)
        text = _SESSION_TOKEN.sub(lambda m: m.group(1) + SECRET_PLACEHOLDER, text)
        text = _ENV_USER.sub(lambda m: m.group(1) + USER_PLACEHOLDER, text)
        text = _USER_PROPERTY.sub(lambda m: m.group(1) + USER_PLACEHOLDER, text)
        text = _EMAIL.sub("<email>", text)
        text = _IP_WITH_PORT.sub("<server-address>", text)
        text = _CONNECTING_TO.sub(lambda m: m.group(1) + "<server-address>", text)
        if self._player_re is not None:
            text = self._player_re.sub(PLAYER_PLACEHOLDER, text)
        return text

    def redact_all(self, items: Iterable[str]) -> list[str]:
        """Redact every string in ``items``."""
        return [self.redact(item) for item in items]
