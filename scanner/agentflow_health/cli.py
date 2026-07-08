"""CLI: agentflow-health scan | serve | report | summarize (decision E4).

Global flags (--profile, --sessions-dir, --out) are accepted both before and
after the subcommand: they live on the root parser with real defaults, and on
each subparser via a SUPPRESS-defaulted parent so a post-subcommand occurrence
overrides without a subparser default clobbering the root value.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import DEFAULT_PROFILE, DEFAULT_SESSIONS_DIR, ScanConfig


def _cfg(args) -> ScanConfig:
    return ScanConfig(
        profile=Path(args.profile).expanduser(),
        sessions_dir=Path(args.sessions_dir).expanduser(),
        out_dir=Path(args.out).expanduser(),
        full=getattr(args, "full", False),
    )


def _add_global_args(parser: argparse.ArgumentParser, suppress: bool) -> None:
    d = argparse.SUPPRESS if suppress else None
    parser.add_argument("--profile", help="Hermes profile path",
                        **({"default": d} if suppress else {"default": str(DEFAULT_PROFILE)}))
    parser.add_argument("--sessions-dir", help="Hermes sessions dir",
                        **({"default": d} if suppress else {"default": str(DEFAULT_SESSIONS_DIR)}))
    parser.add_argument("--out", help="output store",
                        **({"default": d} if suppress else {"default": str(Path.cwd() / ".agentflow-health")}))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentflow-health",
                                     description="Hermes Agentic Workflow Debugger — scanner + local dashboard")
    _add_global_args(parser, suppress=False)
    common = argparse.ArgumentParser(add_help=False)
    _add_global_args(common, suppress=True)

    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", parents=[common], help="scan the profile into versioned JSON manifests")
    p_scan.add_argument("--full", action="store_true", help="bypass the evidence cache (E8)")

    p_serve = sub.add_parser("serve", parents=[common], help="serve the dashboard on localhost")
    p_serve.add_argument("--port", type=int, default=4517)

    sub.add_parser("report", parents=[common], help="export a redacted static HTML report")

    p_sum = sub.add_parser("summarize", parents=[common], help="AI change summary for one version record (on demand)")
    p_sum.add_argument("--process", required=True)
    p_sum.add_argument("--version", required=True)

    args = parser.parse_args(argv)
    cfg = _cfg(args)

    if args.command == "scan":
        from .scan import run_scan
        run_scan(cfg)
        return 0
    if args.command == "serve":
        from .serve import serve
        serve(cfg, port=args.port)
        return 0
    if args.command == "report":
        from .report import render_report
        out = render_report(cfg)
        print(str(out))
        return 0
    if args.command == "summarize":
        from .summarize import summarize_version
        result = summarize_version(cfg.versions_dir, args.process, args.version)
        print(json.dumps(result))
        return 0 if result.get("ok") else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
