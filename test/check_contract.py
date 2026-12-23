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
   one diff for every manifest step (the adjustment loop's input);
5. a raw layer is emitted verbatim and snapshotted (preflight R17 WARN), and
   code that writes files is rejected;
6. a plan with an unknown key warns, and --strict turns that into exit 1;
7. the hand-written skeleton renders and measure.py accepts its plan-less
   manifest (partial-plan mode).

    python test/check_contract.py

Exit code 1 on any failure.  run_all.py calls it after the render cases.
"""
import importlib.util
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILLS = ROOT / ".claude" / "skills"
RENDER = SKILLS / "gmt_plot-plot" / "scripts" / "render_figure.py"
PREFLIGHT = SKILLS / "gmt_plot-plan" / "scripts" / "preflight.py"
MEASURE = SKILLS / "gmt_plot-verify" / "scripts" / "measure.py"
SKELETON = SKILLS / "gmt_plot-plot" / "references" / "handwritten_skeleton.py"


def run(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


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


def raw_plan():
    return {
        "figure": {"width_cm": 10.0, "media": "auto",
                   "page_margin_cm": 1.5, "base_font_pt": 8},
        "map": {"region": [0, 10, 0, 10], "projection": "X10c/8c",
                "frame_cm": [10.0, 8.0], "color_layers": 0},
        "layers": [{
            "id": "base", "type": "raw",
            "code": "fig.basemap(region=[0, 10, 0, 10], "
                    "projection='X10c/8c', frame=['af', 'WSne'])",
            "note": "contract fixture",
        }],
        "elements": [],
    }


def check_raw_and_lint():
    """Raw layers emit + snapshot; unknown keys warn; --strict fails."""
    errs = []
    plan = raw_plan()
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td)
        (p / "plan.json").write_text(json.dumps(plan))

        r = run([sys.executable, str(PREFLIGHT), "plan.json"], td)
        if r.returncode != 0 or "R17" not in r.stdout:
            errs.append(f"raw plan preflight: exit {r.returncode}, no R17")

        r = run([sys.executable, str(RENDER), "plan.json", "--check",
                 "--outdir", "build"], td)
        if r.returncode != 0:
            errs.append(f"raw --check failed: {r.stderr[-200:]}")
        else:
            text = (p / "build" / "gmt_plot.py").read_text()
            if "(raw, not measured)" not in text or "snap(1" not in text:
                errs.append("raw layer not emitted/snapshotted")

        # Unknown key: WARN normally, FAIL under --strict.
        plan["layers"][0]["bogus_option"] = 1
        (p / "plan.json").write_text(json.dumps(plan))
        r = run([sys.executable, str(RENDER), "plan.json", "--check",
                 "--strict", "--outdir", "build2"], td)
        if r.returncode != 1 or "unknown key" not in r.stderr:
            errs.append("unknown key not rejected by --strict")
        r = run([sys.executable, str(RENDER), "plan.json", "--check",
                 "--outdir", "build3"], td)
        if r.returncode != 0:
            errs.append("unknown key failed without --strict")

        # A raw block may draw but not write files.
        plan["layers"][0].pop("bogus_option")
        plan["layers"][0]["code"] += "\nopen('/tmp/should_not_exist', 'w')"
        (p / "plan.json").write_text(json.dumps(plan))
        r = run([sys.executable, str(RENDER), "plan.json", "--check",
                 "--outdir", "build4"], td)
        if r.returncode != 2 or "forbidden" not in r.stderr:
            errs.append(f"forbidden raw code not rejected: {r.returncode}")
    return errs, "raw/lint"


def check_handwritten():
    """Skeleton renders; measure accepts a manifest whose plan is null."""
    errs = []
    with tempfile.TemporaryDirectory() as td:
        build = pathlib.Path(td) / "build"
        build.mkdir()
        shutil.copy2(SKELETON, build / "gmt_plot_hand.py")
        r = run([sys.executable, str(build / "gmt_plot_hand.py")], td)
        if r.returncode != 0:
            return [f"skeleton failed: {r.stderr[-300:]}"], "skeleton"
        r = run([sys.executable, str(MEASURE),
                 "--manifest", "build/manifest.json",
                 "--out", "build/defects.json"], td)
        if r.returncode != 0:
            errs.append(f"partial-plan measure failed: {r.stdout[-300:]}")
        else:
            d = json.loads((build / "defects.json").read_text())
            if d["fail"] or d["defects"]:
                errs.append(f"partial-plan measure defects: {d['defects']}")
    return errs, "skeleton"


def main():
    renderer = load_renderer()
    tests = [("plain frame", check_plain_frame()),
             ("auto page", check_auto_page(renderer)),
             ("fixed page", check_fixed_page(renderer)),
             ("CJK gate", check_cjk_gate()),
             ("previews", check_previews()),
             ("raw/lint", check_raw_and_lint()),
             ("skeleton", check_handwritten())]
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