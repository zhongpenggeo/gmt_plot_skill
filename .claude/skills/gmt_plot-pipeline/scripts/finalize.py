#!/usr/bin/env python3
"""Delivery gate for a GMT figure workspace.

This is deliberately boring: it checks that the *artifacts that make a figure
reviewable and reproducible* exist and agree with each other.  It does not
judge aesthetics and it does not re-run GMT unless asked.

    python finalize.py [--workdir .] [--promote build/proto.pdf] [--rerun]
                       [--ensure] [--force-measure]

Checks
  1. plan.json exists and is the plan named by manifest.json;
  2. plan.md exists (the human-readable view rendered from plan.json);
  3. preflight.json exists and has 0 FAIL (preflight.py writes it by default);
  4. build/manifest.json has a non-null plan, a final PDF and all step PDFs;
  5. plan.route records pattern/reference/fallbacks (including raw_layer
     escape hatches); defects.json has 0 FAIL
     and its fingerprints match the current plan/manifest/final PDF;
  6. build/semantic_audit.json is current and merged into defects.json; the
     render log and log_audit.json are advisory evidence (missing commands or a
     missing log is WARN, not NOT_READY).  A GMT error that is actually present
     in the log remains FAIL;
  7. an editable PyGMT script exists (canonical build/plot.py; legacy names
     are still accepted); WARN when
     the script is newer than build/out.pdf (the PDF is stale);
  8. every acceptance[] visual item and every unverified coverage item has a
     structured PASS in build/visual_check.json with evidence, at least one
     existing reviewed_artifacts path, the current pdf_sha256, and (for
     coverage) a real artifact; visual_check.md is only a human-readable summary;
  9. the final PDF opens and has at least one page;
 10. build/out.pdf is the canonical deliverable (FAIL if final uses another
     name; use --promote to make an existing PDF canonical).

``--ensure`` refreshes only derived verification artifacts: plan.md,
preflight.json, and defects.json.  Measurement is reused when the plan,
manifest, and final-PDF fingerprints in defects.json still match; use
``--force-measure`` after changing checker code.  It never creates a plan,
renders a new figure, or promotes a prototype.  A missing plan or manifest
remains a hard NOT_READY result.  The evaluation harness runs ``--ensure``
automatically after every agent turn, including timeout/budget stop.

`--rerun` verifies the deliverable property, not just "it ran once": the
workspace is copied to a scratch directory, the plan chain (plan.json,
plan.md, preflight.json, defects.json, manifest.json, out.pdf, steps/*.pdf)
is deleted, and the editable script must still produce a fresh PDF.  A script
that reads plan.json at runtime therefore fails delivery, matching the
evaluator's "standalone editable script" rule.

`--promote PDF` copies a chosen intermediate (for example the best prototype)
to build/out.pdf, updates manifest.json, and immediately remeasures so the
provenance hashes stay coherent.  This is the generic escape hatch for the
case where exploration produced a good figure under a test name but the last
command produced an empty experiment.

Exit code: 0 = ready to deliver, 1 = contract errors, 2 = bad invocation.
"""
import argparse
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

SKILLS_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from visual_contract import build_contract  # noqa: E402

# Visual acceptance is a written checkoff, one line per plan.acceptance id.
# Keep the vocabulary small and bilingual; free-form prose is not a verdict.
VISUAL_PASS = re.compile(r"\bPASS\b|通过|✓|✅", re.IGNORECASE)
VISUAL_FAIL = re.compile(r"\bFAIL\b|未通过|✗|❌", re.IGNORECASE)


def load_json(path):
    return json.loads(path.read_text())


def sha256_file(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


# Same exclusions as the evaluator's clean copy: no skill code, no run history.
COPY_IGNORE = shutil.ignore_patterns(
    ".git", ".claude", "runs", "__pycache__", "*.pyc",
    "cases", "test", "GMT_demo")


def _pdf_pages(path):
    """Return page count, or None when the file is not a readable PDF."""
    try:
        import pymupdf  # type: ignore
        return len(pymupdf.open(str(path)))
    except Exception:  # noqa: BLE001 - fall back to a size check
        return None


def defects_current(defect_path, plan_path, manifest_path, wd):
    """Return (is_current, detail) without running measure.py.

    defects.json already stores provenance hashes.  Re-measuring identical
    inputs is one of the main duplicate calls in long traces; reuse is safe
    only when all three inputs still match.
    """
    paths = [pathlib.Path(defect_path), pathlib.Path(plan_path),
             pathlib.Path(manifest_path)]
    if not all(path.exists() for path in paths):
        missing = [str(path) for path in paths if not path.exists()]
        return False, "missing " + ", ".join(missing)
    try:
        defects = load_json(paths[0])
        manifest = load_json(paths[2])
    except Exception as exc:  # noqa: BLE001 - stale/corrupt means remeasure
        return False, f"unreadable provenance: {exc}"
    if not defects.get("generated_at"):
        return False, "defects missing generated_at"
    if defects.get("plan_sha256") != sha256_file(paths[1]):
        return False, "plan changed"
    if defects.get("manifest_sha256") != sha256_file(paths[2]):
        return False, "manifest changed"
    final_value = manifest.get("final")
    if not final_value:
        return False, "manifest.final missing"
    final_path = pathlib.Path(final_value)
    if not final_path.is_absolute():
        candidates = [pathlib.Path(manifest_path).parent / final_path,
                      pathlib.Path(wd) / final_path]
        final_path = next((path for path in candidates if path.exists()),
                          candidates[-1])
    if not final_path.exists():
        return False, f"final PDF missing: {final_path}"
    if defects.get("final_pdf_sha256") != sha256_file(final_path):
        return False, "final PDF changed"
    render_log = pathlib.Path(manifest_path).parent / "render.log"
    if render_log.exists():
        if defects.get("render_log_sha256") != sha256_file(render_log):
            return False, "render log changed or defects lack its fingerprint"
    for key, name in (("log_audit_sha256", "log_audit.json"),
                      ("semantic_audit_sha256", "semantic_audit.json")):
        artifact = pathlib.Path(manifest_path).parent / name
        if not artifact.exists():
            return False, f"{name} missing"
        if defects.get(key) != sha256_file(artifact):
            return False, f"{name} changed or defects lack its fingerprint"
    return True, "plan/manifest/final PDF fingerprints match"


def audit_artifact_errors(path, plan_path, render_log=None, manifest_path=None):
    """Return provenance errors for one independent audit artifact."""
    try:
        data = load_json(path)
    except Exception as exc:  # noqa: BLE001 - stale/corrupt audit evidence
        return [f"无法解析 {path}: {exc}"]
    errors = []
    if plan_path.exists() and data.get("plan_sha256") != sha256_file(plan_path):
        errors.append("plan_sha256 与当前 plan 不一致")
    if render_log is not None and render_log.exists():
        if data.get("render_log_sha256") != sha256_file(render_log):
            errors.append("render_log_sha256 与当前 render.log 不一致")
    if manifest_path is not None and manifest_path.exists():
        if data.get("manifest_sha256") != sha256_file(manifest_path):
            errors.append("manifest_sha256 与当前 manifest 不一致")
    return errors


def clean_copy_rerun(wd, script, timeout=300):
    """Rerun ``script`` with the plan chain removed; return (ok, detail).

    This is deliberately the same shape as the evaluator's S8: copy the
    workspace, delete plan.json / plan.md / preflight.json / defects.json /
    build/manifest.json / output PDFs / step PDFs, then run the script from
    the copy root and from its own directory.  Success requires exit 0 and a
    new, non-empty PDF.  The plan is a design record; the deliverable script
    must not need it at runtime.
    """
    try:
        rel = script.relative_to(wd)
    except ValueError:
        return False, f"{script} 不在工作目录 {wd} 内，无法做干净副本重跑"

    with tempfile.TemporaryDirectory(prefix="gmt_finalize_") as td:
        copy = pathlib.Path(td) / "workspace"
        shutil.copytree(wd, copy, ignore=COPY_IGNORE)
        target = copy / rel
        if not target.exists():
            return False, f"干净副本里找不到 {rel}"

        for name in ("plan.json", "plan.md", "preflight.json", "defects.json",
                     "build/manifest.json", "build/defects.json",
                     "build/preflight.json", "build/out.pdf", "out.pdf"):
            f = copy / name
            if f.exists():
                f.unlink()
        for f in (copy / "build" / "steps").glob("*.pdf"):
            f.unlink()

        before = {p for p in copy.rglob("*.pdf")}
        attempts = []
        for cwd in (copy, target.parent):
            try:
                r = subprocess.run([sys.executable, str(target)], cwd=str(cwd),
                                   capture_output=True, text=True,
                                   timeout=timeout)
            except subprocess.TimeoutExpired:
                attempts.append(f"cwd={cwd.name}: timeout {timeout}s")
                continue

            fresh = sorted(p for p in copy.rglob("*.pdf")
                           if p not in before and p.stat().st_size > 0)
            if r.returncode == 0 and fresh:
                canonical = copy / "build" / "out.pdf"
                pdf = canonical if canonical in fresh else fresh[0]
                pages = _pdf_pages(pdf)
                if pages == 0:
                    attempts.append(f"cwd={cwd.name}: 输出 PDF 没有页面")
                    continue
                where = pdf.relative_to(copy)
                note = f"{where} ({pages} page(s))" if pages else str(where)
                return True, f"干净副本重跑成功：{note}"
            tail = (r.stderr or r.stdout).strip().splitlines()
            attempts.append(
                f"cwd={cwd.name}: exit {r.returncode}"
                + (f", {tail[-1][:200]}" if tail else "")
                + ("" if fresh else ", 未生成新 PDF"))
        return False, "；".join(attempts) or "干净副本重跑失败"


def run_skill_tool(wd, label, argv, timeout):
    """Run a sibling skill script and return an audit record."""
    script = SKILLS_ROOT / argv[0]
    cmd = [sys.executable, str(script)] + [str(arg) for arg in argv[1:]]
    started = pathlib.Path(wd)
    try:
        proc = subprocess.run(
            cmd, cwd=str(started), capture_output=True, text=True,
            timeout=timeout,
        )
        return {
            "action": label,
            "command": cmd,
            "exit": proc.returncode,
            "stdout": proc.stdout[-2000:],
            "stderr": proc.stderr[-2000:],
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "action": label,
            "command": cmd,
            "exit": None,
            "error": f"timeout {timeout}s",
            "stdout": (exc.stdout or "")[-2000:] if isinstance(exc.stdout, str) else "",
            "stderr": (exc.stderr or "")[-2000:] if isinstance(exc.stderr, str) else "",
        }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", default=".")
    ap.add_argument("--plan", default="plan.json")
    ap.add_argument("--preflight", default=None,
                    help="default: preflight.json next to plan")
    ap.add_argument("--manifest", default="build/manifest.json")
    ap.add_argument("--defects", default=None,
                    help="default: build/defects.json, then defects.json")
    ap.add_argument("--visual-check", default="build/visual_check.md")
    ap.add_argument("--visual-json", default="build/visual_check.json")
    ap.add_argument("--script", default=None,
                    help="default: build/plot.py (legacy fallback names accepted)")
    ap.add_argument("--promote", default=None,
                    help="copy this PDF to build/out.pdf and update manifest")
    ap.add_argument("--rerun", action="store_true",
                    help="execute the editable script once and require exit 0")
    ap.add_argument("--ensure", action="store_true",
                    help="refresh plan.md/preflight.json/defects.json from existing inputs")
    ap.add_argument("--force-measure", action="store_true",
                    help="re-run measure even when defects fingerprints match")
    ap.add_argument("--json", dest="json_out", default="build/finalize.json")
    args = ap.parse_args()

    wd = pathlib.Path(args.workdir).resolve()
    errors, warnings = [], []
    checks = {}

    def ok(name, message):
        checks[name] = "PASS"
        print(f"  [ok] {name}: {message}")

    def bad(name, message):
        checks[name] = "FAIL"
        errors.append(f"{name}: {message}")
        print(f"  [FAIL] {name}: {message}")

    def warn(name, message):
        checks[name] = "WARN"
        warnings.append(f"{name}: {message}")
        print(f"  [warn] {name}: {message}")

    def p(value):
        path = pathlib.Path(value)
        return path if path.is_absolute() else wd / path

    plan_path = p(args.plan)
    plan_md = plan_path.with_name("plan.md")
    build = p("build")
    manifest_path = p(args.manifest)
    preflight_path = (p(args.preflight) if args.preflight
                      else plan_path.with_name("preflight.json"))
    defect_path = (p(args.defects) if args.defects
                   else build / "defects.json")
    legacy_defects = p("defects.json")
    if (not defect_path.exists() and not args.defects
            and legacy_defects.exists()):
        defect_path = legacy_defects
    visual_json = p(args.visual_json)
    ensure_actions = []
    measured_after_promote = False

    print(f"finalize: {wd}")

    if args.ensure:
        if not plan_path.exists():
            print("  [skip] --ensure: plan.json missing; cannot refresh derived artifacts")
        else:
            stale_md = (not plan_md.exists()
                        or plan_md.stat().st_mtime + 1 < plan_path.stat().st_mtime)
            if stale_md:
                action = run_skill_tool(
                    wd, "render_plan",
                    ["gmt_plot-plan/scripts/render_plan.py", str(plan_path)], 120)
                ensure_actions.append(action)
                print(f"  [ensure] render_plan exit={action.get('exit')}")
            action = run_skill_tool(
                wd, "preflight",
                ["gmt_plot-plan/scripts/preflight.py", str(plan_path),
                 "--json", str(preflight_path)], 120)
            ensure_actions.append(action)
            print(f"  [ensure] preflight exit={action.get('exit')}")

    # ---- plan ------------------------------------------------------------
    plan = None
    if not plan_path.exists():
        bad("plan", f"{plan_path} 不存在")
    else:
        try:
            plan = load_json(plan_path)
            ok("plan", str(plan_path))
        except Exception as exc:  # noqa: BLE001 - show the real parse error
            bad("plan", f"无法解析 {plan_path}: {exc}")
    if isinstance(plan, dict):
        route = plan.get("route")
        if not isinstance(route, dict):
            bad("route", "plan.route 缺失；交付计划必须记录 pattern/reference/fallbacks")
        else:
            missing = [key for key in ("pattern", "reference", "fallbacks")
                       if key not in route]
            if missing:
                bad("route", f"plan.route 缺少字段：{', '.join(missing)}")
            elif not isinstance(route.get("fallbacks"), list):
                bad("route", "plan.route.fallbacks 必须是数组")
            else:
                ok("route", f"{route.get('pattern')} -> {route.get('reference')}")

    # ---- plan.md (human-readable view) ----------------------------------
    if not plan_md.exists():
        bad("plan_md", f"{plan_md} 不存在；阶段 2 未输出人读版计划")
    else:
        text = plan_md.read_text(errors="replace").strip()
        if len(text) < 40:
            bad("plan_md", f"{plan_md} 内容过短")
        else:
            ok("plan_md", f"{len(text)} chars")
            if (plan_path.exists()
                    and plan_md.stat().st_mtime + 1 < plan_path.stat().st_mtime):
                warn("plan_md", "plan.json 比 plan.md 新；重新运行 render_plan.py")

    # ---- optional promotion ---------------------------------------------
    if args.promote:
        src = p(args.promote)
        if not src.exists():
            bad("promote", f"{src} 不存在")
        elif not manifest_path.exists():
            bad("promote", "manifest.json 不存在，无法登记 promoted final")
        else:
            dst = build / "out.pdf"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            manifest = load_json(manifest_path)
            manifest["final"] = str(dst.resolve())
            manifest["promoted_from"] = str(src.resolve())
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False,
                                                indent=2))
            ok("promote", f"{src.name} -> {dst}")
            if plan_path.exists():
                action = run_skill_tool(
                    wd, "measure_after_promote",
                    ["gmt_plot-verify/scripts/measure.py",
                     "--manifest", str(manifest_path), "--plan", str(plan_path),
                     "--out", str(defect_path)], 300)
                ensure_actions.append(action)
                measured_after_promote = True
                print(f"  [promote] measure exit={action.get('exit')}")

    if (args.ensure and not measured_after_promote
            and plan_path.exists() and manifest_path.exists()):
        current, detail = defects_current(
            defect_path, plan_path, manifest_path, wd)
        if current and not args.force_measure:
            ensure_actions.append({
                "action": "measure_skipped",
                "exit": 0,
                "reason": detail,
            })
            print(f"  [skip] measure: {detail} (use --force-measure to refresh)")
        else:
            if current and args.force_measure:
                print("  [ensure] measure: --force-measure requested")
            elif not current:
                print(f"  [ensure] measure: {detail}")
            action = run_skill_tool(
                wd, "measure",
                ["gmt_plot-verify/scripts/measure.py",
                 "--manifest", str(manifest_path), "--plan", str(plan_path),
                 "--out", str(defect_path)], 300)
            ensure_actions.append(action)
            print(f"  [ensure] measure exit={action.get('exit')}")

    # ---- preflight -------------------------------------------------------
    if not preflight_path.exists():
        bad("preflight", f"{preflight_path} 不存在（preflight.py 默认会写）")
    else:
        try:
            pf = load_json(preflight_path)
            fail = pf.get("fail")
            if fail is None:
                fail = sum(1 for x in pf.get("items", [])
                           if x.get("level") == "FAIL")
            if fail:
                bad("preflight", f"{fail} 个 FAIL；先修 plan 或记录用户裁决")
            else:
                ok("preflight", f"0 FAIL, {pf.get('warn', 0)} WARN")
        except Exception as exc:  # noqa: BLE001
            bad("preflight", f"无法解析 {preflight_path}: {exc}")

    # ---- manifest --------------------------------------------------------
    manifest = None
    if not manifest_path.exists():
        bad("manifest", f"{manifest_path} 不存在")
    else:
        try:
            manifest = load_json(manifest_path)
        except Exception as exc:  # noqa: BLE001
            bad("manifest", f"无法解析 {manifest_path}: {exc}")

    final_path = None
    if manifest is not None:
        manifest_plan = manifest.get("plan")
        if not manifest_plan:
            bad("manifest.plan", "manifest.plan 为空；手写/模板图也必须登记 plan 路径")
        else:
            mp = pathlib.Path(manifest_plan)
            if not mp.is_absolute():
                mp = wd / mp
            if not mp.exists():
                bad("manifest.plan", f"manifest 指向不存在的 {mp}")
            elif plan_path.exists() and mp.resolve() != plan_path.resolve():
                warn("manifest.plan", f"manifest 指向 {mp}，当前检查的是 {plan_path}")
            else:
                ok("manifest.plan", str(mp))

        final_value = manifest.get("final")
        if not final_value:
            bad("manifest.final", "manifest 缺少 final")
        else:
            final_path = pathlib.Path(final_value)
            if not final_path.is_absolute():
                final_path = wd / final_path
            if not final_path.exists():
                bad("manifest.final", f"{final_path} 不存在")
            else:
                ok("manifest.final", str(final_path))

        steps = manifest.get("steps") or []
        if not steps:
            bad("manifest.steps", "没有任何逐步快照")
        else:
            missing = []
            for step in steps:
                f = build / "steps" / step.get("file", "")
                if not f.exists():
                    missing.append(str(f))
            if missing:
                bad("manifest.steps", f"缺少 {len(missing)} 个快照，例：{missing[0]}")
            else:
                ok("manifest.steps", f"{len(steps)} 个快照")

    # ---- defects ---------------------------------------------------------
    defects_data = None
    if not defect_path.exists():
        bad("defects", f"{defect_path} 不存在")
    else:
        try:
            df = load_json(defect_path)
            defects_data = df
            fail = df.get("fail")
            if fail is None:
                fail = sum(1 for x in df.get("defects", [])
                           if x.get("severity") == "FAIL")
            if fail:
                bad("defects", f"{fail} 个 FAIL；先 polish 或让用户明确接受")
            else:
                ok("defects", f"0 FAIL, {df.get('warn', 0)} WARN")
            provenance = []
            if plan_path.exists():
                if df.get("plan_sha256") != sha256_file(plan_path):
                    provenance.append("plan_sha256")
            if manifest_path.exists():
                if df.get("manifest_sha256") != sha256_file(manifest_path):
                    provenance.append("manifest_sha256")
            if final_path is not None and final_path.exists():
                if df.get("final_pdf_sha256") != sha256_file(final_path):
                    provenance.append("final_pdf_sha256")
            if provenance:
                bad("defects.stale",
                    "defects 与当前输入不同源：" + ", ".join(provenance)
                    + "；运行 --ensure 重新测量")
            elif not df.get("generated_at"):
                bad("defects.stale", "defects 缺少 generated_at，无法证明同源")
            else:
                ok("defects.source", "plan/manifest/final PDF 指纹一致")
        except Exception as exc:  # noqa: BLE001
            bad("defects", f"无法解析 {defect_path}: {exc}")

    # ---- complete-figure evidence ---------------------------------------
    # Accuracy comes first: measure, data-domain, semantic audit and visual
    # evidence are the gates.  Render logs are diagnostic evidence; missing
    # commands or a missing log must not fail an otherwise accurate figure.
    render_log = build / "render.log"
    render_log_sha = None
    if not render_log.exists() or render_log.stat().st_size == 0:
        warn("render_log",
             "build/render.log 缺失或为空；仅影响日志审计，不阻断准确性门禁")
    else:
        render_log_sha = sha256_file(render_log)
        ok("render_log", f"{render_log.stat().st_size} bytes")

    log_audit_path = build / "log_audit.json"
    log_audit_data = None
    if not log_audit_path.exists():
        warn("log_audit", "build/log_audit.json 缺失；日志审计按不可用处理")
    else:
        audit_errors = audit_artifact_errors(
            log_audit_path, plan_path, render_log=render_log)
        if audit_errors:
            warn("log_audit", "；".join(audit_errors))
        else:
            try:
                log_audit_data = load_json(log_audit_path)
                summary = log_audit_data.get("summary") or {}
                commands = int(summary.get("commands") or 0)
                if int(summary.get("errors") or 0):
                    bad("log_audit", f"{summary.get('errors')} 个 GMT error")
                elif commands <= 0:
                    warn("log_audit",
                         "render.log 没有 GMT_Call_Command；日志审计降级，"
                         "建议用 run_plot.py 或 closeout.py --run-script 重渲染")
                else:
                    ok("log_audit", f"{commands} commands, "
                       f"{summary.get('warnings', 0)} warnings")
            except Exception as exc:  # noqa: BLE001
                warn("log_audit", f"无法解析 {log_audit_path}: {exc}")

    semantic_path = build / "semantic_audit.json"
    semantic_data = None
    if not semantic_path.exists():
        bad("semantic_audit", "build/semantic_audit.json 缺失；投影/CPT/legend/比例尺语义审计未完成")
    else:
        audit_errors = audit_artifact_errors(
            semantic_path, plan_path, render_log=render_log,
            manifest_path=manifest_path)
        if audit_errors:
            bad("semantic_audit", "；".join(audit_errors))
        else:
            try:
                semantic_data = load_json(semantic_path)
                summary = semantic_data.get("summary") or {}
                if int(summary.get("fail") or 0):
                    bad("semantic_audit", f"{summary.get('fail')} 个语义 FAIL")
                else:
                    ok("semantic_audit",
                       f"{summary.get('colorbars', 0)} colourbar, "
                       f"{summary.get('legends', 0)} legend, "
                       f"{summary.get('scalebars', 0)} scalebar")
                for key, label in (
                        ("projection", "projection"),
                        ("colorbars", "CPT/colorbar"),
                        ("legends", "legend"),
                        ("scalebars", "scalebar")):
                    block = semantic_data.get(key)
                    if not isinstance(block, dict):
                        bad("semantic_audit", f"{label} 证据块缺失")
                        continue
            except Exception as exc:  # noqa: BLE001
                bad("semantic_audit", f"无法解析 {semantic_path}: {exc}")

    if defects_data is not None:
        log_section = defects_data.get("log_audit")
        if not isinstance(log_section, dict):
            warn("defects.log_audit", "defects 没有合并渲染日志审计；仅作日志盲区")
        else:
            render_cov = next(
                (item for item in defects_data.get("coverage") or []
                 if isinstance(item, dict) and item.get("kind") == "RENDER_LOG"),
                None)
            if not render_cov or render_cov.get("status") != "checked":
                warn("defects.log_audit",
                     "RENDER_LOG coverage 不是 checked；作为日志盲区记录")
        sem_section = defects_data.get("semantic_audit")
        if not isinstance(sem_section, dict) or not sem_section.get("coverage"):
            bad("defects.semantic_audit",
                "defects 没有合并语义审计 coverage；重新运行 measure")
        if render_log_sha is not None and defects_data.get("render_log_sha256") != render_log_sha:
            warn("defects.render_log", "defects 的 render.log 指纹过期")
        if log_audit_path.exists() and defects_data.get("log_audit_sha256") != sha256_file(log_audit_path):
            warn("defects.log_audit", "defects 的 log_audit 指纹过期")
        if semantic_path.exists() and defects_data.get("semantic_audit_sha256") != sha256_file(semantic_path):
            bad("defects.semantic_audit", "defects 的 semantic_audit 指纹过期")

    # ---- editable script -------------------------------------------------
    script = None
    if args.script:
        script = p(args.script)
    else:
        for candidate in (build / "plot.py", build / "gmt_plot.py",
                          build / "gmt_plot_hand.py"):
            if candidate.exists():
                script = candidate
                break
    if script is None or not script.exists():
        bad("script", "找不到 build/plot.py（兼容旧脚本名）")
    else:
        text = script.read_text(errors="replace")
        try:
            compile(text, str(script), "exec")
            ok("script", str(script))
        except SyntaxError as exc:
            bad("script", f"{script} 语法错误：{exc}")
        if "savefig" not in text:
            bad("script", "脚本没有 savefig；它不能独立重跑出图")
        if "crop=False" not in text:
            warn("script", "脚本未见 crop=False；页面坐标可能漂移")
        out_pdf = build / "out.pdf"
        if (out_pdf.exists()
                and out_pdf.stat().st_mtime + 1 < script.stat().st_mtime):
            warn("script.fresh",
                 "build/plot.py 比 build/out.pdf 新；交付 PDF 可能是旧版，先重渲染")

        if args.rerun:
            print(f"  [run] {script} (clean copy: plan chain removed)")
            rerun_ok, detail = clean_copy_rerun(wd, script)
            if rerun_ok:
                ok("script.rerun", detail)
            else:
                bad("script.rerun", detail)

    # ---- final PDF -------------------------------------------------------
    pdf = final_path
    if pdf is None or not pdf.exists():
        pdf = build / "out.pdf"
    if not pdf.exists():
        stray = sorted(p for p in build.rglob("*.pdf")
                       if "steps" not in p.relative_to(build).parts)
        hint = ""
        if stray:
            hint = (f"；build/ 下只有 {len(stray)} 个调试 PDF"
                    f"（最新 {stray[-1].relative_to(wd)}），它们不是交付物")
        bad("pdf", "找不到最终 PDF（manifest.final 或 build/out.pdf）" + hint)
    else:
        try:
            import pymupdf  # type: ignore
            doc = pymupdf.open(str(pdf))
            if len(doc) < 1:
                bad("pdf", f"{pdf} 没有页面")
            else:
                ok("pdf", f"{pdf.name}: {len(doc)} page(s)")
        except Exception as exc:  # noqa: BLE001
            warn("pdf", f"无法用 PyMuPDF 打开 {pdf}: {exc}")

        canonical = (build / "out.pdf").resolve()
        if pdf.resolve() != canonical:
            bad("canonical", f"最终文件是 {pdf}，不是 {canonical}；"
                "用 --promote 或重命名收口")

    # ---- structured visual evidence -------------------------------------
    contract = build_contract(plan or {}, defects_data or {})
    visual_ids = contract["visual_ids"]
    coverage_required = set(contract["coverage_required"])
    required_visual = set(contract["required"])

    visual_md = p(args.visual_check)
    if visual_md.exists():
        text = visual_md.read_text(errors="replace").strip()
        if len(text) < 20:
            warn("visual_check.md", f"{visual_md} 内容过短；仅作人读摘要")
        else:
            ok("visual_check.md", f"{len(text)} chars (human narrative)")

    if not required_visual:
        if visual_json.exists():
            ok("visual_check.json", "present; no visual acceptance required")
    elif not visual_json.exists():
        pending = visual_json.with_name("visual_check.pending.json")
        hint = ""
        if pending.exists():
            hint = f"；已生成 {pending.name}，逐项看图后复制为 {visual_json.name}"
        bad("visual_check.json",
            f"{visual_json} 不存在；{len(required_visual)} 个视觉项需要结构化销号"
            f"{hint}。生成清单：python3 "
            f".claude/skills/gmt_plot-pipeline/scripts/visual_inspect.py --workdir . "
            f"--write-visual-scaffold")
    else:
        try:
            vj = load_json(visual_json)
            items = vj.get("items")
            if not isinstance(items, list):
                bad("visual_check.json", "items 必须是数组")
                items = []
            if pdf.exists() and vj.get("pdf_sha256") != sha256_file(pdf):
                bad("visual_check.json",
                    "pdf_sha256 与当前最终 PDF 不一致；重新看图后更新证据")
            if not vj.get("pdf_sha256"):
                bad("visual_check.json", "缺少 pdf_sha256")
            by_id = {}
            for item in items:
                if isinstance(item, dict) and item.get("id"):
                    by_id.setdefault(str(item["id"]), []).append(item)
            missing = sorted(required_visual - set(by_id))
            failed = sorted(aid for aid in required_visual
                            if any(str(item.get("status", "")).upper() != "PASS"
                                   for item in by_id.get(aid, [])))
            no_evidence = sorted(
                aid for aid in required_visual
                if any(not str(item.get("evidence") or "").strip()
                       for item in by_id.get(aid, [])))
            duplicate = sorted(aid for aid in required_visual
                               if len(by_id.get(aid, [])) > 1)
            no_artifact = []
            for aid in sorted(coverage_required):
                for item in by_id.get(aid, []):
                    raw_artifact = item.get("artifact")
                    if not raw_artifact:
                        no_artifact.append(aid)
                        continue
                    artifact = pathlib.Path(str(raw_artifact))
                    if not artifact.is_absolute():
                        artifact = wd / artifact
                    if not artifact.is_file():
                        no_artifact.append(aid)
            no_reviewed = []
            bad_reviewed = []
            for aid in sorted(required_visual):
                for item in by_id.get(aid, []):
                    reviewed = item.get("reviewed_artifacts")
                    if (not isinstance(reviewed, list) or not reviewed
                            or any(not str(value).strip() for value in reviewed)):
                        no_reviewed.append(aid)
                        continue
                    for raw_reviewed in reviewed:
                        artifact = pathlib.Path(str(raw_reviewed))
                        if not artifact.is_absolute():
                            artifact = wd / artifact
                        if not artifact.is_file():
                            bad_reviewed.append(f"{aid}:{raw_reviewed}")
            if missing:
                bad("visual_check.json", "缺少视觉项：" + ", ".join(missing))
            if failed:
                bad("visual_check.json", "视觉项不是 PASS：" + ", ".join(failed))
            if no_evidence:
                bad("visual_check.json", "视觉项缺少 evidence：" + ", ".join(no_evidence))
            if duplicate:
                bad("visual_check.json", "视觉项重复：" + ", ".join(duplicate))
            if no_artifact:
                bad("visual_check.json",
                    "覆盖盲区视觉项缺少存在的 artifact："
                    + ", ".join(sorted(set(no_artifact))))
            if no_reviewed:
                bad("visual_check.json",
                    "视觉项缺少 reviewed_artifacts（必须列出实际打开的文件）："
                    + ", ".join(sorted(set(no_reviewed))))
            if bad_reviewed:
                bad("visual_check.json",
                    "reviewed_artifacts 指向不存在的文件："
                    + ", ".join(sorted(set(bad_reviewed))))
            if not (missing or failed or no_evidence or duplicate or no_artifact
                    or no_reviewed or bad_reviewed):
                ok("visual_check.json",
                   f"{len(required_visual)} 个视觉项结构化销号，PDF 指纹一致")
        except Exception as exc:  # noqa: BLE001
            bad("visual_check.json", f"无法解析 {visual_json}: {exc}")

    # ---- result ----------------------------------------------------------
    result = {"ok": not errors, "errors": errors, "warnings": warnings,
              "checks": checks, "ensure": ensure_actions}
    out = p(args.json_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"-> {'READY' if not errors else 'NOT READY'} "
          f"({len(errors)} error(s), {len(warnings)} warning(s))")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
