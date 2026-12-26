#!/usr/bin/env python3
"""One command from a plan (or editable script) to a reviewable delivery state.

    python closeout.py --workdir . --render-plan plan.json
    python closeout.py --workdir . --run-script build/plot.py
    python closeout.py --workdir .                  # inspect existing build only

The command composes existing tools; it does not duplicate their checks:

1. preflight the plan before a structured render;
2. render with ``render_figure.py`` (preview + measure included), or run an
   editable script with GMT_VERBOSE=d and stderr captured to ``render.log``;
3. build ``build/inspect/`` and ``build/visual_check.pending.json``;
4. run ``finalize.py --ensure`` without an expensive clean-copy rerun unless
   ``--rerun`` is explicit.

Exit codes:
  0  machine checks pass and no visual checkoff is pending
  1  machine/build failure (the full output says which check)
  2  bad invocation
  3  machine checks pass, but visual items still need human/Agent evidence
  4  the workspace is READY-frozen; name a new defect to release it
"""
import argparse
import hashlib
import json
import pathlib
import subprocess
import sys

try:  # optional READY-freeze helper; closeout stays usable without it
    import freeze as freeze_mod
except ModuleNotFoundError:  # pragma: no cover - depends on local install
    freeze_mod = None


SKILLS_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPTS = pathlib.Path(__file__).resolve().parent


def run(cmd, cwd, timeout=600, env=None):
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True,
                          text=True, timeout=timeout, env=env)


def tail(proc, fallback="no output"):
    lines = (proc.stdout or "").strip().splitlines()
    return lines[-1] if lines else fallback


def command(name):
    return sys.executable, str(SCRIPTS / name)


def is_visual_only(error):
    # finalize has already run every non-visual gate.  If the only remaining
    # errors are about visual evidence (missing, stale PDF hash, PENDING,
    # missing crop/artifact), this is the expected human-review state.
    return str(error).startswith("visual_check.json:")


def sha256_file(path):
    path = pathlib.Path(path)
    if not path.exists() or not path.is_file():
        return None
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def evidence_is_current(build, plan_path, manifest_path):
    defects = build / "defects.json"
    checks = [defects, plan_path, manifest_path,
              plan_path.with_name("plan.md"),
              plan_path.with_name("preflight.json")]
    if not all(path.exists() for path in checks):
        return False
    try:
        data = json.loads(defects.read_text())
        manifest = json.loads(manifest_path.read_text())
    except Exception:  # noqa: BLE001 - stale/corrupt means prepare
        return False
    raw_final = manifest.get("final") or str(build / "out.pdf")
    final = pathlib.Path(str(raw_final))
    if not final.is_absolute():
        final = build.parent / final
    return (data.get("plan_sha256") == sha256_file(plan_path)
            and data.get("manifest_sha256") == sha256_file(manifest_path)
            and data.get("final_pdf_sha256") == sha256_file(final))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workdir", default=".")
    ap.add_argument("--plan", default="plan.json")
    ap.add_argument("--outdir", default="build")
    ap.add_argument("--render-plan", nargs="?", const="plan.json",
                    help="structured render this plan before inspection")
    ap.add_argument("--run-script", nargs="?", const="build/plot.py",
                    help="run an editable script with GMT verbose stderr logging")
    ap.add_argument("--rerun", action="store_true",
                    help="also run finalize's clean-copy standalone-script check")
    ap.add_argument("--force-measure", action="store_true",
                    help="refresh measure even when defect fingerprints match")
    ap.add_argument("--defect", default="",
                    help="new defect/user-request id required to release a READY freeze")
    ap.add_argument("--json", default="build/closeout.json")
    args = ap.parse_args()
    if args.render_plan and args.run_script:
        ap.error("--render-plan and --run-script are mutually exclusive")

    wd = pathlib.Path(args.workdir).resolve()
    build = wd / args.outdir
    plan_path = wd / args.plan
    if args.render_plan:
        plan_path = pathlib.Path(args.render_plan)
        if not plan_path.is_absolute():
            plan_path = wd / plan_path
    actions = []
    print(f"closeout: {wd}")

    manifest_path = build / "manifest.json"
    frozen = (freeze_mod.check(wd, plan_path=plan_path,
                               manifest_path=manifest_path)
              if freeze_mod else {})
    if frozen.get("status") in {"FROZEN", "STALE"}:
        if not args.defect.strip():
            status = "FROZEN" if frozen.get("status") == "FROZEN" else "FROZEN_STALE"
            print(f"closeout: {status} ({frozen.get('path')})")
            print("  stop editing; pass --defect <ID> only for a named defect "
                  "or an explicit user polish request")
            _finish(args, wd, build, plan_path,
                    {"status": status, "freeze": frozen,
                     "actions": actions})
            return 4
        record = freeze_mod.release(wd, args.defect, plan_path=plan_path,
                                    manifest_path=manifest_path)
        actions.append({"action": "release_freeze", "defect": args.defect,
                        "previous": record.get("previous")})
        print(f"  [release] freeze released for defect {args.defect}")

    if args.render_plan:
        if not plan_path.exists():
            print(f"closeout: plan missing: {plan_path}", file=sys.stderr)
            return 2
        preflight = plan_path.with_name("preflight.json")
        proc = run([
            sys.executable,
            str(SKILLS_ROOT / "gmt_plot-plan" / "scripts" / "preflight.py"),
            str(plan_path), "--json", str(preflight), "--domain"],
            wd, timeout=180)
        actions.append({"action": "preflight", "exit": proc.returncode,
                        "tail": tail(proc)})
        print(f"  [preflight] exit={proc.returncode}: {tail(proc)}")
        if proc.returncode:
            body = (proc.stdout or "") + (proc.stderr or "")
            print(body[-4000:])
            print("closeout: NOT_READY (preflight FAIL)")
            _finish(args, wd, build, plan_path,
                    {"status": "NOT_READY", "actions": actions})
            return 1

        cmd = [sys.executable,
               str(SKILLS_ROOT / "gmt_plot-plot" / "scripts" / "render_figure.py"),
               str(plan_path), "--outdir", str(build)]
        proc = run(cmd, wd, timeout=600)
        actions.append({"action": "render", "exit": proc.returncode,
                        "tail": tail(proc)})
        print(f"  [render] exit={proc.returncode}: {tail(proc)}")
        if proc.returncode:
            print(((proc.stdout or "") + (proc.stderr or ""))[-4000:])
            print("closeout: NOT_READY (render failed)")
            _finish(args, wd, build, plan_path,
                    {"status": "NOT_READY", "actions": actions})
            return 1

    if args.run_script:
        script = pathlib.Path(args.run_script)
        if not script.is_absolute():
            script = wd / script
        if not script.exists():
            print(f"closeout: script missing: {script}", file=sys.stderr)
            return 2
        log_path = build / "render.log"
        wrapper = SCRIPTS / "run_plot.py"
        proc = run([sys.executable, str(wrapper), "--workdir", str(wd),
                    "--script", str(script), "--plan", str(plan_path),
                    "--log", str(log_path)], wd, timeout=600)
        actions.append({"action": "run_script", "exit": proc.returncode,
                        "log": str(log_path)})
        print(f"  [script] exit={proc.returncode}; log -> {log_path}")
        if proc.stdout:
            print(proc.stdout[-2000:])
        if proc.returncode:
            if proc.stderr:
                print(proc.stderr[-2000:], file=sys.stderr)
            print(f"closeout: NOT_READY (script failed; read {log_path})")
            _finish(args, wd, build, plan_path,
                    {"status": "NOT_READY", "actions": actions})
            return 1

    finalize = SCRIPTS / "finalize.py"
    prepare_required = bool(args.render_plan or args.run_script
                            or args.force_measure)
    if (plan_path.exists() and (build / "manifest.json").exists()
            and (prepare_required or not evidence_is_current(
                build, plan_path, build / "manifest.json"))):
        # Refresh plan.md/preflight/defects before scaffolding visual rows.  If
        # defects is stale, its coverage would otherwise produce a pending list
        # that disagrees with the final finalize pass.
        prepare_cmd = [sys.executable, str(finalize), "--workdir", str(wd),
                       "--plan", str(plan_path), "--manifest",
                       str(build / "manifest.json"), "--ensure",
                       "--json", str(build / "finalize.preinspect.json")]
        if args.force_measure:
            prepare_cmd.append("--force-measure")
        prep = run(prepare_cmd, wd, timeout=600)
        actions.append({"action": "prepare_evidence", "exit": prep.returncode,
                        "tail": tail(prep)})
        print(f"  [evidence] exit={prep.returncode}: {tail(prep)}")
    else:
        ensure_actions = [{"action": "prepare_evidence_skipped", "exit": 0,
                           "reason": "plan/manifest/PDF fingerprints current"}]
        actions.extend(ensure_actions)
        print("  [evidence] skipped: current plan/manifest/PDF fingerprints")

    inspect = SCRIPTS / "visual_inspect.py"
    proc = run([sys.executable, str(inspect), "--workdir", str(wd),
                "--plan", str(plan_path), "--manifest", str(build / "manifest.json"),
                "--write-visual-scaffold"], wd, timeout=180)
    actions.append({"action": "inspect", "exit": proc.returncode,
                    "tail": tail(proc)})
    print(f"  [inspect] exit={proc.returncode}: {tail(proc)}")
    if proc.returncode:
        if proc.stderr:
            print(proc.stderr[-2000:], file=sys.stderr)

    finalize_cmd = [sys.executable, str(finalize), "--workdir", str(wd),
                    "--plan", str(plan_path), "--manifest",
                    str(build / "manifest.json"), "--ensure",
                    "--json", str(build / "finalize.json")]
    if args.rerun:
        finalize_cmd.append("--rerun")
    proc = run(finalize_cmd, wd, timeout=600)
    actions.append({"action": "finalize", "exit": proc.returncode,
                    "tail": tail(proc)})
    print(f"  [finalize] exit={proc.returncode}: {tail(proc)}")

    result = {}
    result_path = build / "finalize.json"
    if result_path.exists():
        try:
            result = json.loads(result_path.read_text())
        except Exception:  # noqa: BLE001
            result = {}
    errors = result.get("errors") or []
    pending_path = build / "visual_check.pending.json"
    pending = []
    if pending_path.exists():
        try:
            pending_data = json.loads(pending_path.read_text())
            pending = (pending_data.get("groups")
                       or pending_data.get("items") or [])
        except Exception:  # noqa: BLE001
            pending = []
    # The scaffold lists every contract id; drop the ones already closed in
    # visual_check.json so "pending" means what is actually still open.
    visual = _load(build / "visual_check.json")
    # A PASS row only counts for the PDF it was written against; a re-render
    # invalidates it (finalize would reject the stale pdf_sha256 anyway).
    visual_current = (visual.get("pdf_sha256")
                      and visual.get("pdf_sha256")
                      == sha256_file(build / "out.pdf"))
    passed_ids = ({str(i.get("id")) for i in (visual.get("items") or [])
                   if isinstance(i, dict)
                   and str(i.get("status", "")).upper() == "PASS"}
                  if visual_current else set())
    pending = [i for i in pending if str(i.get("id")) not in passed_ids]

    if proc.returncode == 0:
        status = "READY"
        code = 0
    elif errors and all(is_visual_only(error) for error in errors) and pending:
        status = "VISUAL_PENDING"
        code = 3
    else:
        status = "NOT_READY"
        code = 1

    payload = {"status": status, "machine_exit": proc.returncode,
               "errors": errors, "pending_visual": [str(i.get("id")) for i in pending],
               "actions": actions}
    _finish(args, wd, build, plan_path, payload)

    print(f"closeout: {status}")
    if status == "READY":
        if freeze_mod:
            print("  READY is frozen: stop editing.  To continue, name a new "
                  "defect/user-request id with --defect <ID>.")
        else:
            print("  stop editing; deliver build/out.pdf + build/plot.py.")
    if pending:
        print("  pending visual: " + ", ".join(str(i.get("id")) for i in pending))
        print("  open: build/inspect/summary.md")
        print("  then close each id (writes PASS + evidence + reviewed files):")
        print("    python3 .claude/skills/gmt_plot-pipeline/scripts/"
              "visual_inspect.py --workdir . --approve <ID> "
              "--evidence '<what you saw>'")
        print("  finish: rerun closeout.py --workdir . "
              "(it runs finalize --ensure)")
    if errors:
        for error in errors[:8]:
            print(f"  - {error}")
    return code


def _write(raw, wd, payload):
    path = pathlib.Path(raw)
    if not path.is_absolute():
        path = wd / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))


def _load(path):
    try:
        return json.loads(pathlib.Path(path).read_text())
    except Exception:  # noqa: BLE001 - missing/corrupt means "no data"
        return {}


def _rel(path, wd):
    try:
        return str(pathlib.Path(path).resolve().relative_to(wd))
    except Exception:  # noqa: BLE001
        return str(path)


def write_report(wd, build, plan_path, payload):
    """Merge the per-tool JSONs into the one file the Agent should read."""
    pre = _load(plan_path.with_name("preflight.json")) if plan_path else {}
    defects = _load(build / "defects.json")
    fin = _load(build / "finalize.json")
    visual = _load(build / "visual_check.json")
    vitems = [i for i in (visual.get("items") or []) if isinstance(i, dict)]
    passed = [str(i.get("id")) for i in vitems
              if str(i.get("status", "")).upper() == "PASS"]
    pdf_hash = sha256_file(build / "out.pdf")
    visual_current = bool(visual.get("pdf_sha256")) and \
        visual.get("pdf_sha256") == pdf_hash
    status = payload.get("status")
    report = {
        "status": status,
        "plan": _rel(plan_path, wd) if plan_path else None,
        "final_pdf": _rel(build / "out.pdf", wd),
        "pdf_sha256": sha256_file(build / "out.pdf"),
        "machine": {
            "preflight": {
                "fail": pre.get("fail"),
                "warn": pre.get("warn"),
                "errors": [i for i in (pre.get("items") or [])
                           if str(i.get("level", "")).upper() == "FAIL"],
            },
            "defects": {"fail": defects.get("fail"),
                        "warn": defects.get("warn")},
            "finalize": {
                "ok": (fin.get("ok") if status in {"READY", "VISUAL_PENDING"}
                       else False),
                "errors": (fin.get("errors")
                           or payload.get("errors") or [])},
        },
        "visual": {"passed": passed if visual_current else [],
                   "stale": [] if visual_current else passed,
                   "pending": payload.get("pending_visual") or [],
                   "pdf_sha256_current": visual_current},
        "errors": payload.get("errors") or [
            f"preflight {i.get('rule')}: {i.get('message') or i.get('msg')}"
            for i in (pre.get("items") or [])
            if str(i.get("level", "")).upper() == "FAIL"][:8],
        "actions": payload.get("actions") or [],
    }
    if status == "READY":
        report["next"] = ["READY：停止编辑，交付 build/out.pdf + build/plot.py"]
    elif status == "VISUAL_PENDING":
        report["next"] = [
            "看 build/inspect/summary.md，再逐项销号：",
            "visual_inspect.py --workdir . --approve <ID> --evidence '<看到的>'",
            "然后重跑 closeout.py --workdir .",
        ]
    elif status and str(status).startswith("FROZEN"):
        report["next"] = ["READY 已冻结；要改先给 --defect <ID>"]
    else:
        report["next"] = ["按 machine.errors / actions 修复后重跑 closeout"]
    out = build / "build_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return out


def _finish(args, wd, build, plan_path, payload):
    _write(args.json, wd, payload)
    report = write_report(wd, build, plan_path, payload)
    print(f"  report: {_rel(report, wd)}")


if __name__ == "__main__":
    sys.exit(main())
