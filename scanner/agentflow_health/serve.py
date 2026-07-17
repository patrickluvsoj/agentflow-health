"""Local dashboard server (decisions E3 + D14).

Python serves the built SPA + generated JSON read-only, and exposes two
trigger endpoints that spawn this same CLI as subprocesses (single writer).
CSRF protection: a per-session token is issued into the served app; trigger
POSTs must carry it and pass a same-origin check. Binds 127.0.0.1 only.
"""
from __future__ import annotations

import json
import secrets
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import REPO_ROOT, ScanConfig

DIST_DIR = REPO_ROOT / "dashboard" / "dist"
MIME = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
        ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png",
        ".woff2": "font/woff2", ".map": "application/json"}


def _candidate_stores(cfg: ScanConfig) -> list[Path]:
    candidates = []
    for base in [Path.cwd(), REPO_ROOT, *Path.cwd().parents]:
        candidate = (base / ".agentflow-health").resolve()
        if candidate != cfg.out_dir.resolve() and (candidate / "manifests" / "index.json").exists():
            candidates.append(candidate)
    seen: set[Path] = set()
    unique = []
    for candidate in candidates:
        if candidate not in seen:
            seen.add(candidate)
            unique.append(candidate)
    return unique


def missing_store_message(cfg: ScanConfig) -> str:
    resolved = cfg.out_dir.resolve()
    index = resolved / "manifests" / "index.json"
    likely = _candidate_stores(cfg)
    suggestion = f" likely existing store: {likely[0]} (pass --out explicitly if intended)." if likely else " likely repo/parent store not found."
    return (
        f"no Agentflow Health store at resolved --out {resolved} (missing {index}) — "
        f"run `agentflow-health scan --profile {cfg.profile} --sessions-dir {cfg.sessions_dir} --out {resolved}` first;"
        f"{suggestion}"
    )


def make_handler(cfg: ScanConfig, token: str):
    scan_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj).encode())

        def _check_trigger_auth(self) -> bool:
            # D14: same-origin + per-session token. Localhost bind alone does not
            # stop cross-origin browser POSTs.
            origin = self.headers.get("Origin") or ""
            host = self.headers.get("Host") or ""
            host_name = host.split(":", 1)[0].lower()
            if host_name not in ("127.0.0.1", "localhost", "[::1]", "::1"):
                return False
            if origin and host and origin not in (f"http://{host}", f"https://{host}"):
                return False
            return self.headers.get("X-AFH-Token") == token

        def _check_localhost_get(self) -> bool:
            host = (self.headers.get("Host") or "").split(":", 1)[0].lower()
            return host in ("127.0.0.1", "localhost", "[::1]", "::1", "")

        def do_GET(self) -> None:
            if not self._check_localhost_get():
                self._json(403, {"error": "forbidden: localhost host header required"})
                return
            path = self.path.split("?", 1)[0]
            if path == "/api/index":
                f = cfg.manifests_dir.parent / "index.json"
                if f.exists():
                    self._send(200, f.read_bytes())
                else:
                    self._json(404, {"error": missing_store_message(cfg)})
                return
            if path.startswith("/api/workflow/"):
                wid = path.rsplit("/", 1)[1]
                f = cfg.manifests_dir / f"{Path(wid).name}.json"
                if f.exists():
                    self._send(200, f.read_bytes())
                else:
                    self._json(404, {"error": f"unknown workflow {wid}"})
                return
            if path == "/api/session-token":
                # same-origin fetch from the SPA; used for trigger POSTs
                self._json(200, {"token": token})
                return
            # static SPA
            rel = "index.html" if path in ("/", "") else path.lstrip("/")
            target = (DIST_DIR / rel).resolve()
            try:
                target.relative_to(DIST_DIR.resolve())
                inside_dist = True
            except ValueError:
                inside_dist = False
            if not inside_dist:
                self._json(403, {"error": "forbidden: static path escapes dashboard root"})
                return
            if not target.is_file():
                target = DIST_DIR / "index.html"  # SPA fallback
            if target.is_file():
                self._send(200, target.read_bytes(), MIME.get(target.suffix, "application/octet-stream"))
            else:
                self._send(200, b"<html><body style='font-family:monospace;background:#041c1c;color:#ffe6cb;padding:2rem'>"
                                b"dashboard not built yet \xe2\x80\x94 run: cd dashboard && pnpm install && pnpm build"
                                b"</body></html>", "text/html")

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            if not self._check_trigger_auth():
                self._json(403, {"error": "forbidden: missing/invalid token or cross-origin request"})
                return
            if path == "/api/trigger/scan":
                if not scan_lock.acquire(blocking=False):
                    self._json(409, {"error": "scan already in progress"})
                    return
                def _run():
                    try:
                        subprocess.run(
                            [sys.executable, "-m", "agentflow_health.cli",
                             "--profile", str(cfg.profile), "--sessions-dir", str(cfg.sessions_dir),
                             "--out", str(cfg.out_dir), "scan"],
                            timeout=600, cwd=str(REPO_ROOT),
                        )
                    finally:
                        scan_lock.release()
                threading.Thread(target=_run, daemon=True).start()
                self._json(202, {"ok": True, "status": "scan started"})
                return
            if path == "/api/trigger/summarize":
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except json.JSONDecodeError:
                    self._json(400, {"error": "bad json"})
                    return
                proc_id, version = body.get("process_id"), body.get("version")
                if not proc_id or not version:
                    self._json(400, {"error": "process_id and version required"})
                    return
                result = subprocess.run(
                    [sys.executable, "-m", "agentflow_health.cli", "--out", str(cfg.out_dir),
                     "summarize", "--process", str(proc_id), "--version", str(version)],
                    capture_output=True, text=True, timeout=120, cwd=str(REPO_ROOT),
                )
                try:
                    self._send(200, result.stdout.strip().encode() or b'{"ok": false, "error": "no output"}')
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return
            self._json(404, {"error": "unknown endpoint"})

    return Handler


def serve(cfg: ScanConfig, port: int = 4517, open_browser: bool = False) -> None:
    if not (cfg.manifests_dir.parent / "index.json").exists():
        raise SystemExit(missing_store_message(cfg))
    token = secrets.token_urlsafe(24)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(cfg, token))
    url = f"http://127.0.0.1:{port}/"
    print(f"[agentflow-health] dashboard: {url}  (bound to localhost only)", file=sys.stderr)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
