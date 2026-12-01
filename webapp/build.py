"""Build the single-file web app (webapp/dist/index.html).

The page embeds the JavaScript port of the MCA engine (engine-core.js,
engine-rules.js, engine-jar.js). It analyses logs instantly in the browser;
files never leave the user's computer. The JS engine is checked against the
Python engine with:  python webapp/parity_cases.py && node webapp/parity_test.mjs

Usage::

    python webapp/build.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "webapp"
FIXTURES = ROOT / "tests" / "fixtures"
OUTPUT = WEB / "dist" / "index.html"
ENGINE = ("engine-core.js", "engine-rules.js", "engine-jar.js")

# Synthetic fixtures used by the "Ver exemplo" button (laid out like an instance folder).
EXAMPLE = {
    "logs/latest.log": "fabric_mixin_failure.log",
    "crash-reports/crash-2026-12-01_11.02.44-server.txt": "neoforge_1211_nosuchmethod_crash.txt",
    "hs_err_pid4242.log": "hs_err_pid4242.log",
}


def _script_safe(text: str) -> str:
    """Make text safe to place inside a <script> element."""
    return text.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def build() -> Path:
    engine = "\n".join((WEB / name).read_text(encoding="utf-8") for name in ENGINE)
    example = {target: (FIXTURES / name).read_text(encoding="utf-8") for target, name in EXAMPLE.items()}
    html = (WEB / "template.html").read_text(encoding="utf-8")
    for marker, value in (
        ("/*__MCA_ENGINE__*/", _script_safe(engine)),
        ("/*__MCA_EXAMPLE__*/{}", _script_safe(json.dumps(example, ensure_ascii=False))),
    ):
        if marker not in html:
            raise SystemExit(f"marker {marker} not found in template")
        html = html.replace(marker, value)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(html, encoding="utf-8", newline="\n")
    return OUTPUT


if __name__ == "__main__":
    out = build()
    print(f"wrote {out} ({out.stat().st_size // 1024} KiB)")
