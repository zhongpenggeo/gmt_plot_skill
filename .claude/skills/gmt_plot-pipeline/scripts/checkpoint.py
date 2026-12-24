#!/usr/bin/env python3
"""Report whether the workspace has reached a pipeline checkpoint.

    python checkpoint.py --workdir . --stage plan
    python checkpoint.py --workdir . --stage render
    python checkpoint.py --workdir . --stage verify
    python checkpoint.py --workdir . --stage delivery

Exit 0 only when the requested stage's artifacts exist and their JSON gates
are clean.  This is deliberately a *checkpoint*, not a renderer: it never
creates files, reruns preflight/measure, or reads plan.json at figure runtime.
Use it early and often so a budget cap cannot leave the workspace without a
plan or a PDF.
"""
import argparse
import json
import pathlib
import sys

STAGES = ("plan", "render", "verify", "delivery")


def _load(path):
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def _first(paths):
    for p in paths:
        if p.exists():
            return p
    return None


def _gate(path, key="fail"):
    data = _load(path) if path else None
    if not isinstance(data, dict):
        return None
    value = data.get(key)
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if key == "ok" and isinstance(data.get("ok"), bool):
        return data["ok"]
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workdir", default=".")
    ap.add_argument("--stage", choices=STAGES, default="render")
    args = ap.parse_args()

    wd = pathlib.Path(args.workdir).resolve()
    plan = _first([wd / "plan.json", wd / "build" / "plan.json"])
    preflight = wd / "preflight.json"
    manifest = wd / "build" / "manifest.json"
    pdf = _first([wd / "build" / "out.pdf", wd / "out.pdf"])
    defects = _first([wd / "defects.json", wd / "build" / "defects.json"])
    visual = wd / "build" / "visual_check.md"
    finalize = wd / "build" / "finalize.json"
    script = _first([wd / "build" / "plot.py",
                     wd / "build" / "gmt_plot.py",
                     wd / "build" / "gmt_plot_hand.py"])
    plan_md = _first([wd / "plan.md", wd / "build" / "plan.md"])

    checks = []
    checks.append(("plan.json", plan is not None, str(plan or "缺失")))
    checks.append(("plan.md", plan_md is not None, str(plan_md or "缺失")))
    pre_ok = preflight.exists() and _gate(preflight) == 0
    checks.append(("preflight.json fail=0", pre_ok,
                   str(preflight) if preflight.exists() else "缺失"))
    if args.stage in ("render", "verify", "delivery"):
        checks.append(("build/manifest.json", manifest.exists(),
                       str(manifest) if manifest.exists() else "缺失"))
        checks.append(("build/out.pdf", pdf is not None and pdf.stat().st_size > 0,
                       str(pdf or "缺失")))
    if args.stage in ("verify", "delivery"):
        def_ok = defects is not None and _gate(defects) == 0
        checks.append(("defects.json fail=0", def_ok,
                       str(defects) if defects else "缺失"))
        checks.append(("build/visual_check.md", visual.exists()
                       and bool(visual.read_text().strip()),
                       str(visual) if visual.exists() else "缺失"))
    if args.stage == "delivery":
        fin = _load(finalize) if finalize.exists() else None
        checks.append(("build/finalize.json ok", isinstance(fin, dict)
                       and bool(fin.get("ok")), str(finalize)
                       if finalize.exists() else "缺失"))
        checks.append(("build/gmt_plot*.py", script is not None,
                       str(script or "缺失")))

    print(f"checkpoint: stage={args.stage} workdir={wd}")
    for name, ok, detail in checks:
        print(f"  [{'OK' if ok else 'MISSING'}] {name:28s} {detail}")
    bad = [name for name, ok, _ in checks if not ok]
    if bad:
        print(f"  -> NOT READY ({len(bad)} missing/invalid)")
        nxt = {
            "plan": "先写 plan.json，再跑 preflight.py",
            "render": "先跑 render_figure.py 或 build/plot.py，产出 build/out.pdf",
            "verify": "跑 measure.py 到 0 FAIL，并写 build/visual_check.md",
            "delivery": "跑 finalize.py --rerun，直到 build/finalize.json ok=true",
        }[args.stage]
        print(f"  next: {nxt}")
        return 1
    print("  -> READY")
    return 0


if __name__ == "__main__":
    sys.exit(main())