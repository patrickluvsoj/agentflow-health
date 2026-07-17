"""Redacted static HTML report (S9). Every value HTML-escaped; manifest data is
already redacted at derive time — this layer adds escaping + omits diffs."""
from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path

from .config import ScanConfig
from .redaction import redact_text
from .serve import missing_store_message

_BADGE = {"error": "#ff5d57", "warning": "#ffbd38", "unknown": "#8aa3a0", "ok": "#77d657", "never_run": "#8aa3a0"}


def _esc(v) -> str:
    if v is None:
        return "<span class='muted'>unknown</span>"
    public = str(v).replace(str(Path.home()), "~")
    public, _ = redact_text(public)
    return html.escape(public)


def _run_row(run: dict) -> str:
    err = (run.get("error") or {}).get("message")
    # Static reports are intentionally less detailed than the local inspector:
    # omit multiline stdout/tool dumps and retain only a bounded summary line.
    if err:
        err = str(err).splitlines()[0][:300]
    return (
        f"<tr><td>{_esc(run.get('started_at'))}</td>"
        f"<td style='color:{_BADGE.get(run['status'], '#ccc')}'>{_esc(run['status'])}</td>"
        f"<td>{_esc(run['evidence']['source'])}{' (legacy)' if run['evidence'].get('legacy') else ''}</td>"
        f"<td class='err'>{_esc(err) if err else ''}</td></tr>"
    )


def _artifact_item(node: dict) -> str:
    if node.get("redacted"):
        return f"<li><code>{_esc(node.get('label'))}</code> — <b>redacted — open locally</b></li>"
    return f"<li><code>{_esc(node.get('path') or node.get('label'))}</code> — {_esc(node['state'])}</li>"


def render_report(cfg: ScanConfig) -> Path:
    manifests_dir = cfg.manifests_dir
    index_path = manifests_dir.parent / "index.json"
    if not manifests_dir.is_dir() or not index_path.is_file():
        raise SystemExit(missing_store_message(cfg))
    manifests = [json.loads(f.read_text()) for f in sorted(manifests_dir.glob("*.json"))]
    index = json.loads(index_path.read_text())

    sections = []
    for m in sorted(manifests, key=lambda x: {"error": 0, "warning": 1, "unknown": 2, "ok": 3}[x["status"]]):
        procs = []
        for p in m["processes"]:
            runs = "".join(_run_row(r) for r in p["runs"][:10]) or "<tr><td colspan='4' class='muted'>no run history found</td></tr>"
            missing_html = "<b style='color:#ffbd38'>missing</b>"
            refs = "".join(
                f"<li><code>{_esc(r.get('path'))}</code> — {'exists' if r.get('exists') else missing_html}</li>"
                for r in p["definition_refs"]
            )
            procs.append(
                f"<details><summary><b>{_esc(p['name'])}</b> "
                f"<span style='color:{_BADGE.get(p['status'], '#ccc')}'>[{_esc(p['status'])}]</span> "
                f"<span class='muted'>{_esc(p['type'])} · {_esc(p.get('current_version'))}</span></summary>"
                f"<ul>{refs}</ul><table><tr><th>started</th><th>status</th><th>evidence</th><th>error</th></tr>{runs}</table></details>"
            )
        arts = "".join(_artifact_item(n) for n in m["data_nodes"])
        findings = "".join(
            f"<li>[{_esc(f['severity'])}] {_esc(f['message'])}</li>" for f in m["health_findings"]
        )
        wc = m.get("what_changed")
        wc_html = (
            f"<p>{wc['change_count']} change(s) since last known good ({_esc(wc['since'])})</p>"
            if wc else "<p class='muted'>no known-good baseline yet</p>"
        )
        sections.append(
            f"<section><h2>{_esc(m['name'])} "
            f"<span style='color:{_BADGE[m['status']]}'>[{m['status'].upper()}]</span></h2>"
            f"{''.join(procs)}"
            f"<h3>Artifacts</h3><ul>{arts or '<li class=muted>none declared</li>'}</ul>"
            f"<h3>What changed</h3>{wc_html}"
            f"<h3>Findings</h3><ul>{findings or '<li class=muted>none</li>'}</ul></section>"
        )

    meta = (
        f"profile {_esc(index['profile_path'])} · scanned {_esc(index['generated_at'])} · "
        f"scanner v{_esc(index['scanner_version'])}"
        + (" · <b style='color:#ffbd38'>PARTIAL SCAN</b>" if index.get("partial") else "")
    )
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><title>agentflow-health report</title>
<style>
body{{background:#041c1c;color:#e8f0ee;font:15px/1.55 ui-monospace,SF Mono,Menlo,monospace;max-width:960px;margin:2rem auto;padding:0 1rem}}
h1,h2{{color:#ffe6cb}} section{{border:1px solid #14403c;border-radius:8px;padding:1rem;margin:1rem 0;background:#062825}}
table{{border-collapse:collapse;width:100%;font-size:13px}} td,th{{border-bottom:1px solid #14403c;padding:4px 8px;text-align:left;vertical-align:top}}
.muted{{color:#8aa3a0}} .err{{color:#ff9d97;max-width:420px;word-break:break-word}} code{{color:#ffe6cb}}
details{{margin:.5rem 0}} summary{{cursor:pointer}}
</style></head><body>
<h1>Hermes Agentic Workflow Debugger — static report</h1>
<p class="muted">{meta}</p>
{''.join(sections)}
<p class="muted">Sensitive values are redacted at derive time; this export contains no raw diffs, session content, or secrets.</p>
</body></html>"""

    cfg.reports_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = cfg.reports_dir / f"report-{ts}.html"
    out.write_text(doc)
    return out
