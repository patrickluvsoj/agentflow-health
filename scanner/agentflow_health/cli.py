"""CLI: agentflow-health scan | serve | report | summarize (decision E4).

Global flags (--profile, --sessions-dir, --out) are accepted both before and
after the subcommand: they live on the root parser with real defaults, and on
each subparser via a SUPPRESS-defaulted parent so a post-subcommand occurrence
overrides without a subparser default clobbering the root value.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import jsonschema

from . import DEFINITION_SCHEMA_VERSION, RUN_RECORD_SCHEMA_VERSION, SCHEMA_VERSION, __version__
from .config import DEFAULT_PROFILE, DEFAULT_SESSIONS_DIR, REPO_ROOT, SCHEMA_DIR, ScanConfig, load_schema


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


def _version_envelope() -> dict:
    return {
        "package_version": __version__,
        "definition_schema_version": DEFINITION_SCHEMA_VERSION,
        "manifest_schema_version": SCHEMA_VERSION,
        "run_record_schema_version": RUN_RECORD_SCHEMA_VERSION,
    }


def _print_json(obj: dict) -> None:
    print(json.dumps(obj, indent=2, sort_keys=True))


def _json_pointer_diag(d: dict, severity: str | None = None) -> dict:
    out = dict(d)
    out.setdefault("pointer", out.get("json_pointer", "/"))
    out.setdefault("json_pointer", out["pointer"])
    if severity:
        out.setdefault("severity", severity)
    else:
        out.setdefault("severity", "error")
    return out


def _summary(diagnostics: list[dict], **extra) -> dict:
    summary = {
        "errors": sum(1 for d in diagnostics if d.get("severity") in ("error", "critical")),
        "warnings": sum(1 for d in diagnostics if d.get("severity") == "warning"),
    }
    summary.update(extra)
    return summary


def _envelope(command: str, cfg: ScanConfig, *, mode: str, ok: bool, status: str,
              diagnostics: list[dict] | None = None, warnings: list[dict] | None = None,
              summary: dict | None = None, next_command: str | None = None,
              **extra) -> dict:
    diagnostics = [_json_pointer_diag(d) for d in (diagnostics or [])]
    warnings = [_json_pointer_diag(w, "warning") for w in (warnings or [])]
    output = {
        "store": str(cfg.out_dir),
        "index_path": str(cfg.manifests_dir.parent / "index.json"),
    }
    env = {
        "contract_version": 1,
        "command": command,
        "mode": mode,
        "ok": ok,
        "status": status,
        "profile_path": str(cfg.profile),
        "output": output,
        "store": output["store"],
        "index_path": output["index_path"],
        "summary": summary if summary is not None else _summary(diagnostics + warnings),
        "diagnostics": diagnostics,
        "warnings": warnings,
        "next_command": next_command,
    }
    env.update(extra)
    return env


def _arg_present(argv: list[str], name: str) -> bool:
    return any(a == name or a.startswith(f"{name}=") for a in argv)


def _diag(code: str, path: Path, message: str, *, severity: str,
          expected: str, got: str, next_action: str, pointer: str = "/") -> dict:
    return _json_pointer_diag({
        "code": code,
        "path": str(path),
        "pointer": pointer,
        "message": message,
        "expected": expected,
        "got": got,
        "next_action": next_action,
    }, severity)


def _nearest_existing_parent(path: Path) -> Path:
    path = path.resolve()
    for candidate in [path, *path.parents]:
        if candidate.exists():
            return candidate
    return path.anchor and Path(path.anchor) or Path("/")


def _doctor(cfg: ScanConfig, *, mode: str = "json") -> tuple[int, dict]:
    diagnostics: list[dict] = []
    index_path = cfg.manifests_dir.parent / "index.json"
    next_scan = f"agentflow-health scan --profile {cfg.profile} --sessions-dir {cfg.sessions_dir} --out {cfg.out_dir}"
    if not index_path.exists():
        diagnostics.append(_diag(
            "AFH-STORE-001", index_path,
            "No Agentflow Health manifest store exists yet.",
            severity="warning",
            expected="manifests/index.json from a prior scan",
            got="missing store",
            next_action=next_scan,
        ))
    if not cfg.profile.exists():
        diagnostics.append(_diag(
            "AFH-PROFILE-001", cfg.profile, "Hermes profile path does not exist.",
            severity="error",
            expected="existing Hermes profile directory",
            got="missing profile",
            next_action="Pass --profile with the Hermes profile you want to scan.",
        ))
    jobs_file = cfg.jobs_file
    if not jobs_file.exists():
        diagnostics.append(_diag(
            "AFH-JOBS-001", jobs_file, "Hermes cron jobs.json does not exist.",
            severity="error",
            expected="readable profile cron/jobs.json",
            got="missing jobs.json",
            next_action="Pass --profile with a Hermes profile containing cron/jobs.json, or run Hermes cron setup first.",
        ))
    elif not os.access(jobs_file, os.R_OK):
        diagnostics.append(_diag(
            "AFH-JOBS-002", jobs_file, "Hermes cron jobs.json is not readable.",
            severity="error",
            expected="readable profile cron/jobs.json",
            got="unreadable jobs.json",
            next_action="Fix jobs.json permissions or choose a readable profile.",
        ))
    if not cfg.sessions_dir.exists():
        diagnostics.append(_diag(
            "AFH-SESSIONS-001", cfg.sessions_dir, "Hermes sessions directory does not exist; chat attribution will be skipped.",
            severity="warning",
            expected="existing Hermes sessions directory",
            got="missing sessions directory",
            next_action="Pass --sessions-dir if Hermes sessions live somewhere else, or continue with cron-only evidence.",
        ))
    nearest = _nearest_existing_parent(cfg.out_dir)
    if cfg.out_dir.exists() and not cfg.out_dir.is_dir():
        diagnostics.append(_diag(
            "AFH-OUT-001", cfg.out_dir, "Requested --out exists but is not a directory.",
            severity="error",
            expected="directory output store path",
            got="file",
            next_action="Choose a directory path for --out.",
        ))
    elif not os.access(nearest, os.W_OK):
        diagnostics.append(_diag(
            "AFH-OUT-002", nearest, "Nearest existing output-store parent is not writable.",
            severity="error",
            expected="writable output store or parent directory",
            got="not writable",
            next_action=f"Choose a writable --out path or fix permissions on {nearest}.",
        ))
    for schema_path in sorted(SCHEMA_DIR.glob("*.schema.json")):
        try:
            jsonschema.Draft202012Validator.check_schema(load_schema(schema_path.name))
        except Exception as e:  # pragma: no cover - defensive against schema-package specifics
            diagnostics.append(_diag(
                "AFH-SCHEMA-001", schema_path, f"Schema failed Draft 2020-12 check_schema: {e}",
                severity="error",
                expected="valid Draft 2020-12 JSON Schema",
                got=e.__class__.__name__,
                next_action=f"Fix schema/{schema_path.name} before scanning.",
            ))
    dist_index = REPO_ROOT / "dashboard" / "dist" / "index.html"
    if not dist_index.exists():
        diagnostics.append(_diag(
            "AFH-DASHBOARD-001", dist_index, "Built dashboard dist/index.html is missing.",
            severity="error",
            expected="dashboard production build at dashboard/dist/index.html",
            got="missing dashboard build",
            next_action="Run `cd dashboard && pnpm install && pnpm build`.",
        ))
    summary = _summary(diagnostics)
    ok = summary["errors"] == 0
    envelope = _envelope(
        "doctor", cfg, mode=mode, ok=ok, status="ready" if ok else "error",
        diagnostics=diagnostics, summary=summary,
        next_command=next_scan if ok else next((d["next_action"] for d in diagnostics if d.get("severity") in ("error", "critical")), next_scan),
    )
    return (0 if ok else 1), envelope


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentflow-health",
                                     description="Hermes Agentic Workflow Debugger — scanner + local dashboard")
    parser.add_argument("--version", action="store_true", help="print scanner and schema versions")
    parser.add_argument("--json", action="store_true", help="print command result as JSON where supported")
    _add_global_args(parser, suppress=False)
    common = argparse.ArgumentParser(add_help=False)
    _add_global_args(common, suppress=True)

    sub = parser.add_subparsers(dest="command", required=False)

    p_scan = sub.add_parser("scan", parents=[common], help="scan the profile into versioned JSON manifests")
    p_scan.add_argument("--full", action="store_true", help="bypass the evidence cache (E8)")
    p_scan.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="print scan result envelope as JSON")

    p_serve = sub.add_parser("serve", parents=[common], help="serve the dashboard on localhost")
    p_serve.add_argument("--port", type=int, default=4517)
    p_serve.add_argument("--open", action="store_true", help="open the dashboard URL in the default browser")

    p_validate = sub.add_parser("validate-definition", parents=[common], help="validate a WorkflowDefinition JSON file")
    p_validate.add_argument("path")
    p_validate.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="print validation envelope as JSON")
    p_validate.add_argument("--diff-against", help="optional JSON file to compare against after validation")

    p_doctor = sub.add_parser("doctor", parents=[common], help="check local scanner/dashboard store readiness")
    p_doctor.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="print diagnostic envelope as JSON")

    sub.add_parser("report", parents=[common], help="export a redacted static HTML report")

    p_sum = sub.add_parser("summarize", parents=[common], help="AI change summary for one version record (on demand)")
    p_sum.add_argument("--process", required=True)
    p_sum.add_argument("--version", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    raw_argv = list(argv) if argv is not None else sys.argv[1:]
    explicit_profile = _arg_present(raw_argv, "--profile")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        # argparse uses exit 0 for --help and exit 2 for usage errors.
        return int(exc.code or 0)

    if args.version:
        env = _version_envelope()
        if args.json:
            _print_json(env)
        else:
            print(
                "agentflow-health "
                f"{env['package_version']} "
                f"(definition {env['definition_schema_version']}, "
                f"manifest {env['manifest_schema_version']}, "
                f"run-record {env['run_record_schema_version']})"
            )
        return 0

    if not args.command:
        parser.print_usage(sys.stderr)
        return 2

    cfg = _cfg(args)

    if args.command == "scan":
        from .scan import run_scan
        index = run_scan(cfg)
        next_cmd = f"agentflow-health serve --out {cfg.out_dir}"
        if args.json:
            summary = dict(index.get("summary") or {})
            envelope = _envelope(
                "scan", cfg, mode="json", ok=True,
                status="partial" if index.get("partial") else "ready",
                diagnostics=[], summary=summary, next_command=next_cmd,
                workflow_count=len(index.get("workflows", [])),
                partial=index.get("partial", False),
                missing_store_guidance=None,
            )
            _print_json(envelope)
        else:
            print(f"ready: {next_cmd}")
        return 0
    if args.command == "serve":
        from .serve import serve
        serve(cfg, port=args.port, open_browser=args.open)
        return 0
    if args.command == "validate-definition":
        from .definition_loader import validate_definition_file
        result = validate_definition_file(
            Path(args.path).expanduser(),
            Path(args.diff_against).expanduser() if args.diff_against else None,
            profile=cfg.profile,
            explicit_profile=explicit_profile,
        )
        diagnostics = result.get("diagnostics", [])
        warnings = result.get("warnings", [])
        status = "ready" if result.get("ok") else "error"
        envelope = _envelope(
            "validate-definition", cfg, mode="json" if args.json else "human",
            ok=bool(result.get("ok")), status=status,
            diagnostics=diagnostics, warnings=warnings,
            summary=_summary(diagnostics + warnings),
            next_command=f"agentflow-health scan --profile {cfg.profile} --sessions-dir {cfg.sessions_dir} --out {cfg.out_dir}" if result.get("ok") else (diagnostics[0].get("next_action") if diagnostics else None),
            path=result.get("path"),
            definition_schema_version=result.get("definition_schema_version"),
            diff=result.get("diff"),
        )
        if args.json:
            _print_json(envelope)
        else:
            if envelope["ok"]:
                print(f"ready: valid workflow definition: {result['path']}")
                if envelope["next_command"]:
                    print(f"next: {envelope['next_command']}")
                for w in envelope.get("warnings", []):
                    print(f"warning {w['code']} {w['json_pointer']}: {w['message']}")
                if envelope.get("diff"):
                    print(envelope["diff"])
            else:
                d = envelope["diagnostics"][0]
                print(f"error: {d['code']} {d['path']} {d['json_pointer']}: {d['message']}", file=sys.stderr)
                print(f"next: {d['next_action']}", file=sys.stderr)
        return 0 if envelope["ok"] else 1
    if args.command == "doctor":
        rc, envelope = _doctor(cfg, mode="json" if args.json else "human")
        if args.json:
            _print_json(envelope)
        else:
            if envelope["ok"]:
                print(f"ready: {envelope['next_command']}")
                for w in envelope.get("diagnostics", []):
                    if w.get("severity") == "warning":
                        print(f"warning {w['code']}: {w['message']}")
            else:
                d = next((d for d in envelope["diagnostics"] if d.get("severity") in ("error", "critical")), envelope["diagnostics"][0])
                print(f"error: {d['code']} {d['message']}", file=sys.stderr)
                print(f"next: {d['next_action']}", file=sys.stderr)
        return rc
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
