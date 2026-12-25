#!/usr/bin/env python3
"""Delivery gate for a GMT figure workspace.

This is deliberately boring: it checks that the *artifacts that make a figure
reviewable and reproducible* exist and agree with each other.  It does not
judge aesthetics and it does not re-run GMT unless asked.

    python finalize.py [--workdir .] [--promote build/proto.pdf] [--rerun]

Checks
  1. plan.json exists and is the plan named by manifest.json;
  2. plan.md exists (the human-readable view rendered from plan.json);
  3. preflight.json exists and has 0 FAIL (preflight.py writes it by default);
  4. build/manifest.json has a non-null plan, a final PDF and all step PDFs;
  5. defects.json exists and has 0 FAIL;
  6. an editable PyGMT script exists (canonical build/plot.py; legacy
     build/gmt_plot.py / build/gmt_plot_hand.py still accepted); WARN when
     the script is newer than build/out.pdf (the PDF is stale);
  7. build/visual_check.md exists and is non-empty, and every
     acceptance[] item with check.type=="visual" is checked off there by id
     with PASS/通过 (FAIL/未通过 is a blocker);
  8. the final PDF opens and has at least one page;
  9. build/out.pdf is the canonical deliverable (WARN if final uses another
     name; use --promote to make an existing PDF canonical).

`--rerun` verifies the deliverable property, not just "it ran once": the
workspace is copied to a scratch directory, the plan chain (plan.json,
plan.md, preflight.json, defects.json, manifest.json, out.pdf, steps/*.pdf)
is deleted, and the editable script must still produce a fresh PDF.  A script
that reads plan.json at runtime therefore fails delivery, matching the
evaluator's "standalone editable script" rule.

`--promote PDF` copies a chosen intermediate (for example the best prototype)
to build/out.pdf and updates manifest.json.  This is the generic escape hatch
for the case where exploration produced a good figure under a test name but
the last command produced an empty experiment.

Exit code: 0 = ready to deliver, 1 = contract errors, 2 = bad invocation.
"""
import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

# Visual acceptance is a written checkoff, one line per plan.acceptance id.
# Keep the vocabulary small and bilingual; free-form prose is not a verdict.
VISUAL_PASS = re.compile(r"\bPASS\b|通过|✓|✅", re.IGNORECASE)
VISUAL_FAIL = re.compile(r"\bFAIL\b|未通过|✗|❌", re.IGNORECASE)


def load_json(path):
    return json.loads(path.read_text())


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
    ap.add_argument("--script", default=None,
                    help="default: build/plot.py, then build/gmt_plot.py, "
                         "then build/gmt_plot_hand.py")
    ap.add_argument("--promote", default=None,
                    help="copy this PDF to build/out.pdf and update manifest")
    ap.add_argument("--rerun", action="store_true",
                    help="execute the editable script once and require exit 0")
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
    build = p("build")
    manifest_path = p(args.manifest)
    preflight_path = (p(args.preflight) if args.preflight
                      else plan_path.with_name("preflight.json"))

    print(f"finalize: {wd}")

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

    # ---- plan.md (human-readable view) ----------------------------------
    plan_md = plan_path.with_name("plan.md")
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
    defect_path = (p(args.defects) if args.defects
                   else build / "defects.json")
    if not defect_path.exists() and not args.defects:
        defect_path = p("defects.json")
    if not defect_path.exists():
        bad("defects", f"{defect_path} 不存在")
    else:
        try:
            df = load_json(defect_path)
            fail = df.get("fail")
            if fail is None:
                fail = sum(1 for x in df.get("defects", [])
                           if x.get("severity") == "FAIL")
            if fail:
                bad("defects", f"{fail} 个 FAIL；先 polish 或让用户明确接受")
            else:
                ok("defects", f"0 FAIL, {df.get('warn', 0)} WARN")
        except Exception as exc:  # noqa: BLE001
            bad("defects", f"无法解析 {defect_path}: {exc}")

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
        bad("script", "找不到 build/plot.py、build/gmt_plot.py 或 "
                      "build/gmt_plot_hand.py")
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

    # ---- visual check ----------------------------------------------------
    visual = p(args.visual_check)
    visual_text = ""
    if not visual.exists():
        bad("visual_check", f"{visual} 不存在；阶段 4.1 未留证据")
    else:
        visual_text = visual.read_text(errors="replace").strip()
        if len(visual_text) < 20:
            bad("visual_check", f"{visual} 内容过短")
        else:
            ok("visual_check", f"{len(visual_text)} chars")

    # A visual acceptance item is not closed by prose.  Each id must appear on
    # a line with an explicit PASS/通过 verdict; FAIL/未通过 blocks delivery.
    visual_ids = []
    for item in (plan or {}).get("acceptance") or []:
        if not isinstance(item, dict):
            continue
        check = item.get("check")
        if isinstance(check, dict) and check.get("type") == "visual":
            visual_ids.append(str(item.get("id", "?")))
    if not visual_ids:
        warn("acceptance", "plan.acceptance 没有 visual 项；视觉自检无逐条销号对象")
    elif not visual_text:
        # The missing/short visual_check error above already explains it.
        pass
    else:
        lines = visual_text.splitlines()
        missing, failed = [], []
        for aid in visual_ids:
            pattern = re.compile(
                rf"(?<![A-Za-z0-9_]){re.escape(aid)}(?![A-Za-z0-9_])")
            hits = [ln for ln in lines if pattern.search(ln)]
            if any(VISUAL_FAIL.search(ln) for ln in hits):
                failed.append(aid)
            elif not any(VISUAL_PASS.search(ln) for ln in hits):
                missing.append(aid)
        if failed:
            bad("acceptance", f"visual acceptance 未通过：{', '.join(failed)}")
        if missing:
            bad("acceptance",
                f"visual acceptance 未在 {visual.name} 逐条销号："
                f"{', '.join(missing)}（每条 id 一行，带 PASS/通过）")
        elif not failed:
            ok("acceptance", f"{len(visual_ids)} 个 visual 项已逐条销号")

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
            warn("canonical", f"最终文件是 {pdf}，不是 {canonical}；"
                 "用 --promote 或重命名收口")

    # ---- result ----------------------------------------------------------
    result = {"ok": not errors, "errors": errors, "warnings": warnings,
              "checks": checks}
    out = p(args.json_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"-> {'READY' if not errors else 'NOT READY'} "
          f"({len(errors)} error(s), {len(warnings)} warning(s))")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())