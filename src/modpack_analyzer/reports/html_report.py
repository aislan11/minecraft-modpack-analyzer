"""Self-contained HTML report (``report.html``).

Design goals:

* dark, semi-transparent ("glass") cards that are easy on the eyes;
* a sticky top bar with section links, and findings that can be filtered by
  severity and collapsed;
* **no JavaScript and no external resources** (fonts, images, scripts): the
  severity filter uses hidden radio buttons and the CSS ``:has()`` selector;
  browsers without ``:has()`` simply show every finding;
* every value taken from logs is HTML-escaped, so a malicious log line cannot
  inject markup.
"""

from __future__ import annotations

from html import escape

from modpack_analyzer.models import AnalysisResult, Diagnosis, Evidence, Severity
from modpack_analyzer.reports._text import DISCLAIMER, STATUS_TEXT, environment_rows, summary_sentence

_CSS = """
:root{color-scheme:dark;--bg1:#0b0f17;--bg2:#121a2b;--glass:rgba(255,255,255,.055);--glass2:rgba(255,255,255,.09);
--line:rgba(255,255,255,.12);--text:#e7ebf3;--muted:#98a2b6;--accent:#7aa7ff;--code:rgba(0,0,0,.35);
--critical:#ff6b6b;--high:#ff9f5a;--medium:#f2c94c;--low:#6fb3ff;--informational:#a3acbd;--ok:#5fd39a}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:84px}
body{margin:0;min-height:100vh;color:var(--text);font:15px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,Ubuntu,sans-serif;
background:radial-gradient(1200px 600px at 10% -10%,#1d2a4a 0,transparent 60%),
radial-gradient(900px 500px at 110% 10%,#2a1838 0,transparent 55%),linear-gradient(180deg,var(--bg1),var(--bg2));
background-attachment:fixed}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
code,pre{font:12.5px/1.5 ui-monospace,SFMono-Regular,Consolas,"Liberation Mono",monospace}
.glass{background:var(--glass);border:1px solid var(--line);border-radius:14px;
-webkit-backdrop-filter:blur(14px) saturate(140%);backdrop-filter:blur(14px) saturate(140%);
box-shadow:0 8px 30px rgba(0,0,0,.25)}
header.top{position:sticky;top:0;z-index:10;margin:0;border-radius:0;border-width:0 0 1px;padding:10px 22px;
display:flex;flex-wrap:wrap;align-items:center;gap:10px 18px;background:rgba(11,15,23,.72)}
header.top b{font-size:15px;letter-spacing:.2px}header.top nav{display:flex;flex-wrap:wrap;gap:6px}
header.top nav a{padding:4px 10px;border-radius:999px;border:1px solid var(--line);color:var(--text);font-size:13px;
background:var(--glass)}header.top nav a:hover{background:var(--glass2);text-decoration:none}
.wrap{max-width:1240px;margin:0 auto;padding:22px}
.hero{padding:18px 20px;margin-bottom:16px}.hero h1{margin:0 0 4px;font-size:22px}
.muted{color:var(--muted)}.small{font-size:13px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin:14px 0 4px}
.stat{padding:10px 14px}.stat b{display:block;font-size:24px;line-height:1.2}
.layout{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:18px;align-items:start}
@media (max-width:980px){.layout{grid-template-columns:minmax(0,1fr)}aside{position:static!important}}
@media (max-width:640px){header.top{padding:8px 12px}header.top nav{flex-wrap:nowrap;overflow-x:auto;max-width:100%;
scrollbar-width:none}header.top nav a{white-space:nowrap}.wrap{padding:12px}
.stats{grid-template-columns:repeat(auto-fit,minmax(96px,1fr))}}
main,aside{min-width:0}td,th{overflow-wrap:anywhere}td code{white-space:normal}
aside{position:sticky;top:76px;display:flex;flex-direction:column;gap:14px}
section{margin-bottom:18px}h2{font-size:16px;margin:0 0 10px;display:flex;align-items:center;gap:8px}
h2 .count{font-size:12px;color:var(--muted);font-weight:500}
.panel{padding:14px 16px}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);
vertical-align:top}th{color:var(--muted);font-weight:600;font-size:13px}tr:last-child td,tr:last-child th{border-bottom:0}
.kv th{width:42%}
.filters{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 12px}.filters input{position:absolute;opacity:0;pointer-events:none}
.filters label{cursor:pointer;padding:5px 12px;border-radius:999px;border:1px solid var(--line);font-size:13px;
background:var(--glass);user-select:none}.filters label:hover{background:var(--glass2)}
.filters input:checked+label{background:rgba(122,167,255,.18);border-color:var(--accent)}
.filters input:focus-visible+label{outline:2px solid var(--accent);outline-offset:2px}
#findings:has(#f-critical:checked) .finding:not(.sev-critical),
#findings:has(#f-high:checked) .finding:not(.sev-critical):not(.sev-high),
#findings:has(#f-confirmed:checked) .finding:not(.st-confirmed),
#findings:has(#f-hypothesis:checked) .finding:not(.st-hypothesis){display:none}
details.finding{margin:0 0 10px;padding:0;overflow:hidden;border-left:4px solid var(--sev)}
details.finding>summary{list-style:none;cursor:pointer;padding:12px 16px;display:grid;
grid-template-columns:auto minmax(0,1fr) auto;gap:4px 12px;align-items:center}
details.finding>summary::-webkit-details-marker{display:none}
details.finding>summary:hover{background:var(--glass2)}
.num{color:var(--muted);font-variant-numeric:tabular-nums}.title{font-weight:600}
.sub{grid-column:2/4;font-size:13px;color:var(--muted)}
.chev{color:var(--muted);transition:transform .15s}details[open]>summary .chev{transform:rotate(90deg)}
.body{padding:2px 18px 14px}.body h4{margin:14px 0 6px;font-size:13px;color:var(--muted);text-transform:uppercase;
letter-spacing:.6px}.body ol{margin:0;padding-left:22px}.body li{margin:3px 0}
.badge{display:inline-block;padding:1px 9px;border-radius:999px;font-size:12px;font-weight:600;
border:1px solid currentColor;margin-right:6px;white-space:nowrap}
.sev-critical{--sev:var(--critical)}.sev-high{--sev:var(--high)}.sev-medium{--sev:var(--medium)}
.sev-low{--sev:var(--low)}.sev-informational{--sev:var(--informational)}.badge.sev{color:var(--sev)}
pre{background:var(--code);border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin:4px 0 10px;
overflow-x:auto;white-space:pre-wrap;word-break:break-word}
.where{font-size:12px;color:var(--muted)}
details.more>summary{cursor:pointer;color:var(--muted);font-size:13px;margin:4px 0}
.note{border-left:4px solid var(--accent)}.empty{padding:18px;border-left:4px solid var(--ok)}
ul.files{margin:0;padding-left:18px}ul.files li{margin:2px 0;word-break:break-all}
footer{margin:26px 0 8px;text-align:center;font-size:12px;color:var(--muted)}
@supports not ((backdrop-filter:blur(1px)) or (-webkit-backdrop-filter:blur(1px))){.glass{background:rgba(26,33,48,.92)}}
@media print{:root{color-scheme:light}body{background:#fff;color:#000}.glass{background:#fff;box-shadow:none;
border-color:#ccc;backdrop-filter:none}header.top,.filters{display:none}details.finding:not([open])>.body{display:block}
aside{position:static}}
"""

_FILTERS = (
    ("f-all", "All", True),
    ("f-critical", "Critical only", False),
    ("f-high", "High and above", False),
    ("f-confirmed", "Confirmed", False),
    ("f-hypothesis", "Hypotheses", False),
)


def _e(value: object) -> str:
    return escape(str(value), quote=True)


def _evidence_html(items: list[Evidence]) -> str:
    return "".join(
        f'<div class="where">{_e(ev.source)}{", line " + _e(ev.line) if ev.line else ""}</div><pre>{_e(ev.text)}</pre>'
        for ev in items
    )


def _finding(index: int, d: Diagnosis) -> str:
    sev = d.severity.value
    opened = " open" if d.severity in (Severity.CRITICAL, Severity.HIGH) and index <= 5 else ""
    steps = "".join(f"<li>{_e(s)}</li>" for s in d.steps)
    evidence = ""
    if d.evidence:
        evidence = (
            f'<details class="more" open><summary>Evidence ({len(d.evidence)})</summary>'
            f"{_evidence_html(d.evidence)}</details>"
        )
    return (
        f'<details class="finding glass sev-{sev} st-{d.status.value}" id="finding-{index}"{opened}>'
        f'<summary><span class="num">#{index}</span><span class="title">{_e(d.title)}</span>'
        f'<span class="chev" aria-hidden="true">&#9656;</span>'
        f'<span class="sub"><span class="badge sev">{_e(sev)}</span>'
        f'<span class="badge">confidence: {_e(d.confidence.value)}</span>'
        f'<span class="badge">{_e(d.status.value)}</span> component <code>{_e(d.component)}</code></span></summary>'
        f'<div class="body"><p>{_e(d.explanation)}</p>'
        f'<p class="muted small">{_e(STATUS_TEXT[d.status])} &middot; rule <code>{_e(d.rule_id)}</code></p>'
        f"<h4>Recommended steps</h4><ol>{steps}</ol>"
        f"{evidence}</div></details>"
    )


def _findings_section(result: AnalysisResult) -> str:
    if not result.diagnoses:
        return (
            '<section id="findings"><h2>Findings</h2><div class="glass empty">No known problem pattern was found. '
            "This does not prove the pack is healthy: MCA only recognises documented patterns. Check the "
            "repeated messages and root exceptions below.</div></section>"
        )
    ds = result.diagnoses
    counts = {
        "f-all": len(ds),
        "f-critical": sum(d.severity is Severity.CRITICAL for d in ds),
        "f-high": sum(d.severity in (Severity.CRITICAL, Severity.HIGH) for d in ds),
        "f-confirmed": sum(d.status.value == "confirmed" for d in ds),
        "f-hypothesis": sum(d.status.value == "hypothesis" for d in ds),
    }
    filters = "".join(
        f'<input type="radio" name="sevfilter" id="{fid}"{" checked" if checked else ""}>'
        f'<label for="{fid}">{label} ({counts[fid]})</label>'
        for fid, label, checked in _FILTERS
    )
    cards = "".join(_finding(i, d) for i, d in enumerate(result.diagnoses, 1))
    return (
        f'<section id="findings"><h2>Findings <span class="count">{len(result.diagnoses)}</span></h2>'
        f'<div class="filters" role="radiogroup" aria-label="Filter findings">{filters}</div>{cards}</section>'
    )


def render_html(result: AnalysisResult) -> str:
    """Render ``result`` as a standalone HTML document."""
    c = result.counts
    stats = "".join(
        f'<div class="stat glass"><b>{_e(c[key])}</b><span class="muted small">{label}</span></div>'
        for key, label in (
            ("diagnoses", "findings"),
            ("fatal", "fatal"),
            ("errors", "errors"),
            ("warnings", "warnings"),
            ("files", "files analysed"),
        )
    )
    env_rows = "".join(f"<tr><th>{_e(k)}</th><td>{_e(v)}</td></tr>" for k, v in environment_rows(result.environment))
    nav = ['<a href="#findings">Findings</a>']

    main: list[str] = [_findings_section(result)]
    if result.root_causes:
        nav.append('<a href="#root">Root exceptions</a>')
        main.append(
            f'<section id="root"><h2>Root exceptions <span class="count">{len(result.root_causes)}</span></h2>'
            '<div class="glass panel"><p class="muted small">The deepest "Caused by" of each error, most relevant '
            f"first.</p>{_evidence_html(result.root_causes)}</div></section>"
        )
    if result.error_groups:
        nav.append('<a href="#repeated">Repeated messages</a>')
        rows = "".join(
            f"<tr><td>{g.count}</td><td>{_e(g.level)}</td><td class=\"small\">{_e(g.source)}:{g.first_line}</td>"
            f"<td><code>{_e(g.example[:220])}</code></td></tr>"
            for g in result.error_groups
        )
        main.append(
            f'<section id="repeated"><h2>Repeated messages <span class="count">{len(result.error_groups)}</span></h2>'
            '<div class="glass panel"><table><tr><th>Count</th><th>Level</th><th>First seen</th><th>Message</th></tr>'
            f"{rows}</table></div></section>"
        )
    if result.references:
        nav.append('<a href="#refs">Stack references</a>')
        rows = "".join(
            f"<tr><td><code>{_e(r['component'])}</code></td><td>{_e(r['kind'])}</td><td>{_e(r['count'])}</td></tr>"
            for r in result.references
        )
        main.append(
            '<section id="refs"><h2>Components in error stack traces</h2><div class="glass panel">'
            '<p class="muted small">Appearing here means the code was running when an error happened, not that it '
            f"caused it.</p><table><tr><th>Component</th><th>Evidence</th><th>References</th></tr>{rows}</table>"
            "</div></section>"
        )
    if result.mods:
        nav.append('<a href="#mods">Mods</a>')
        rows = "".join(
            f"<tr><td>{_e(m.mod_id)}</td><td>{_e(m.version or '')}</td><td class=\"small\">{_e(m.file_name or '')}</td>"
            f"<td class=\"small muted\">{_e(m.source)}</td></tr>"
            for m in result.mods
        )
        main.append(
            f'<section id="mods"><h2>Mods <span class="count">{len(result.mods)}</span></h2><div class="glass panel">'
            '<details class="more"><summary>Show mod list</summary><table><tr><th>Mod ID</th><th>Version</th>'
            f"<th>File</th><th>Source</th></tr>{rows}</table></details></div></section>"
        )

    files = "".join(
        f"<li><code>{_e(d.path)}</code> <span class=\"muted small\">{_e(d.kind.value)}, {d.total_lines} lines"
        f"{' (truncated)' if d.truncated else ''}</span></li>"
        for d in result.documents
    )
    aside = [
        f'<div class="glass panel" id="environment"><h2>Environment</h2><table class="kv">{env_rows}</table></div>',
        f'<div class="glass panel"><h2>Analysed files</h2><ul class="files">{files}</ul></div>',
    ]
    nav.append('<a href="#environment">Environment</a>')
    if result.notes:
        nav.append('<a href="#notes">Notes</a>')
        notes = "".join(f"<li>{_e(n)}</li>" for n in result.notes)
        aside.append(
            f'<div class="glass panel note" id="notes"><h2>Notes <span class="count">{len(result.notes)}</span></h2>'
            f'<ul class="files small">{notes}</ul></div>'
        )

    redaction = "personal information redacted" if result.redacted else "<b>redaction disabled</b>"
    return (
        "<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="dark">'
        "<title>MCA report</title>"
        f"<style>{_CSS}</style></head><body>"
        f'<header class="top glass"><b>Minecraft Modpack Analyzer</b><nav>{"".join(nav)}</nav></header>'
        '<div class="wrap">'
        '<div class="hero glass"><h1>Crash analysis report</h1>'
        f'<div class="muted small">MCA {_e(result.tool_version)} &middot; {_e(result.analyzed_at)} &middot; {redaction}</div>'
        f"<p>{_e(summary_sentence(result))}</p>"
        f'<div class="stats">{stats}</div>'
        f'<p class="muted small">{_e(DISCLAIMER)}</p></div>'
        f'<div class="layout"><main>{"".join(main)}</main><aside>{"".join(aside)}</aside></div>'
        "<footer>Generated locally by MCA. Nothing was uploaded. Review the report before sharing it.</footer>"
        "</div></body></html>\n"
    )
