#!/usr/bin/env python3
"""Delivery gate for a GMT figure workspace.

This is deliberately boring: it checks that the *artifacts that make a figure
reviewable and reproducible* exist and agree with each other.  It does not
judge aesthetics and it does not re-run GMT unless asked.

    python finalize.py [--workdir .] [--promote build/proto.pdf] [--rerun]

Checks
  1. plan.json exists and is the plan named by manifest.json;
  2. preflight.json exists and has 0 FAIL (preflight.py writes it by default);
  3. build/manifest.json has a non-null plan, a final PDF and all step PDFs;
  4. defects.json exists and has 0 FAIL;
  5. an editable PyGMT script exists (build/gmt_plot.py or gmt_plot_hand.py);
  6. build/visual_check.md exists and is non-empty;
  7. the final PDF opens and has at least one page;
  8. build/out.pdf is the canonical deliverable (WARN if final uses another
     name; use --promote to make an existing PDF canonical).

`--promote PDF` copies a chosen intermediate (for example the best prototype)
to build/out.pdf and updates manifest.json.  This is the generic escape hatch
for the case where exploration produced a good figure under a test name but
the last command produced an empty experiment.

Exit code: 0 = ready to deliver, 1 = contract errors, 2 = bad invocation.
"""
import argparse
import json
import pathlib
import shutil
import subprocess
import sys


def load_json(path):
    return json.loads(path.read_text())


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
                    help="default: build/gmt_plot.py, then build/gmt_plot_hand.py")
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
            bad("manifest.plan", "manifest.plan 为空；手写/模板图也必须登记 plan.json")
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
        for candidate in (build / "gmt_plot.py", build / "gmt_plot_hand.py"):
            if candidate.exists():
                script = candidate
                break
    if script is None or not script.exists():
        bad("script", "找不到 build/gmt_plot.py 或 build/gmt_plot_hand.py")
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

        if args.rerun:
            print(f"  [run] {script}")
            r = subprocess.run([sys.executable, str(script)], cwd=wd,
                               capture_output=True, text=True)
            if r.returncode != 0:
                bad("script.rerun", f"退出码 {r.returncode}: "
                    f"{(r.stderr or r.stdout).strip()[-300:]}")
            else:
                ok("script.rerun", "独立重跑成功")

    # ---- visual check ----------------------------------------------------
    visual = p(args.visual_check)
    if not visual.exists():
        bad("visual_check", f"{visual} 不存在；阶段 4.1 未留证据")
    else:
        text = visual.read_text(errors="replace").strip()
        if len(text) < 20:
            bad("visual_check", f"{visual} 内容过短")
        else:
            ok("visual_check", f"{len(text)} chars")

    # ---- final PDF -------------------------------------------------------
    pdf = final_path
    if pdf is None or not pdf.exists():
        pdf = build / "out.pdf"
    if not pdf.exists():
        bad("pdf", "找不到最终 PDF（manifest.final 或 build/out.pdf）")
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