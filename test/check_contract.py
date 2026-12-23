#!/usr/bin/env python3
"""Contract guards for the renderer / preflight / preview chain.

These are the fixes that came out of the five evaluation cases and the trace
analysis, kept as machine checks so they cannot silently regress:

1. generated scripts force ``MAP_FRAME_TYPE='plain'`` (GMT 6.7's fancy
   default draws a checkerboard frame on rectangular projections);
2. ``media="auto"`` produces the page recorded in manifest.json, and a fixed
   A4 page still uses A4 with the content centred;
3. Chinese figure text is rejected by preflight R16 unless
   ``figure.cjk_ready`` + ``figure.cjk_font`` are declared;
4. every rendered build has preview/index.json, contact.png, and one PNG plus
   one diff for every manifest step (the adjustment loop's input).

    python test/check_contract.py

Exit code 1 on any failure.  run_all.py calls it after the render cases.
"""
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
RENDER = ROOT / ".claude" / "skills" / "gmt_plot-plot" / "scripts" / "render_figure.py"
PREFLIGHT = ROOT / ".claude" / "skills" / "gmt_plot-plan" / "scripts" / "preflight.py"


def load_renderer():
    spec = importlib.util.spec_from_file_location("render_figure_contract", RENDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_plain_frame():
    bad = []
    for script in sorted((ROOT / "test").glob("*/build/gmt_plot.py")):
        text = script.read_text()
        if "MAP_FRAME_TYPE='plain'" not in text:
            bad.append(str(script.relative_to(ROOT)))
    return bad, f"{len(list((ROOT / 'test').glob('*/build/gmt_plot.py')))} scripts"


def check_auto_page(renderer):
    bad = []
    for plan_path in sorted((ROOT / "test").glob("*/plan.json")):
        manifest_path = plan_path.parent / "build" / "manifest.json"
        if not manifest_path.exists():
            continue
        plan = json.loads(plan_path.read_text())
        if plan.get("figure", {}).get("media", "auto") != "auto":
            continue
        fw, fh = plan["map"]["frame_cm"]
        want_media, _, want_page, _ = renderer.page_layout(plan, fw, fh)
        got = json.loads(manifest_path.read_text()).get("page_cm")
        if not got or any(abs(got[i] - want_page[i]) > 0.01 for i in range(2)):
            bad.append(f"{plan_path.parent.name}: manifest {got} != {list(want_page)} ({want_media})")
    return bad, "auto pages"


def check_fixed_page(renderer):
    plan = json.loads((ROOT / "test" / "regional_relief" / "plan.json").read_text())
    plan["figure"]["media"] = "A4"
    fw, fh = plan["map"]["frame_cm"]
    media, shift, page, _ = renderer.page_layout(plan, fw, fh)
    errs = []
    if media != "A4" or page != (21.0, 29.7):
        errs.append(f"A4 -> {media} {page}")
    if shift[0] <= 0 or shift[1] <= 0:
        errs.append(f"A4 not centred: shift={shift}")
    return errs, "fixed A4"


def check_cjk_gate():
    base = json.loads((ROOT / "test" / "scs_relief" / "plan.json").read_text())
    frame = base["map"]["frame"]
    base["map"]["frame"] = frame + ["+t中文标题"]
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td) / "plan.json"
        p.write_text(json.dumps(base, ensure_ascii=False))
        r = subprocess.run([sys.executable, str(PREFLIGHT), str(p)],
                           capture_output=True, text=True)
        if r.returncode != 1 or "R16" not in r.stdout:
            return [f"Chinese plan not rejected: exit {r.returncode}"], "CJK reject"
        base["figure"]["cjk_ready"] = True
        base["figure"]["cjk_font"] = "Noto Sans CJK SC"
        p.write_text(json.dumps(base, ensure_ascii=False))
        r = subprocess.run([sys.executable, str(PREFLIGHT), str(p)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            return [f"declared CJK plan still rejected: {r.stdout[-300:]}"], "CJK accept"
    return [], "CJK gate"


def check_previews():
    """Every rendered build must expose the contact sheet and per-step diffs."""
    bad, seen = [], 0
    for manifest_path in sorted((ROOT / "test").glob("*/build/manifest.json")):
        build = manifest_path.parent
        name = build.parent.name
        pdir = build / "preview"
        index_path = pdir / "index.json"
        if not index_path.exists():
            bad.append(f"{name}: missing preview/index.json")
            continue
        seen += 1
        manifest = json.loads(manifest_path.read_text())
        index = json.loads(index_path.read_text())
        if not (pdir / str(index.get("contact", ""))).exists():
            bad.append(f"{name}: missing preview/contact.png")
        entries = index.get("steps", [])
        if len(entries) != len(manifest.get("steps", [])):
            bad.append(f"{name}: {len(entries)} previews vs "
                       f"{len(manifest.get('steps', []))} steps")
        for e in entries:
            for key in ("png", "diff"):
                fname = e.get(key)
                if not fname or not (pdir / fname).exists():
                    bad.append(f"{name}: missing {key} for step {e.get('index')}")
                    break
    return bad, f"{seen} builds"


def main():
    renderer = load_renderer()
    tests = [("plain frame", check_plain_frame()),
             ("auto page", check_auto_page(renderer)),
             ("fixed page", check_fixed_page(renderer)),
             ("CJK gate", check_cjk_gate()),
             ("previews", check_previews())]
    bad = 0
    for name, (errs, note) in tests:
        if errs:
            bad += len(errs)
            print(f"FAIL {name}")
            for e in errs:
                print(f"     {e}")
        else:
            print(f"ok   {name} ({note})")
    print(f"contract: {'PASS' if not bad else 'FAIL'} ({bad} problem(s))")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())