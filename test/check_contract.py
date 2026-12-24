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
7. the hand-written skeleton requires a minimal plan, registers it in the
   manifest, and measure.py runs the full G2 checks on it;
8. preflight keeps style deviations as WARN but still hard-fails an
   undeclared element overlap (a declared relation is the whitelist);
9. a relation-driven stacked legend renders through ``_stack_position`` and
   measure.py G6 confirms the measured gap (and rejects a wrong gap);
10. measure.py T3 catches text drawn on top of legend swatches;
11. a categorical OGR/GMT layer is audited, converted to ``> -G`` segments,
    and the generated script explains its parameters for hand editing;
12. the optional final-review packet is built deterministically (PNG + request
    + plan + defects + JSON contract), and the review validator normalises the
    model's JSON and recomputes the verdict;
13. preflight writes preflight.json by default and R20 rejects empty plans,
    bad render modes, missing frame/perspective and malformed panels;
14. measure.py assembles a frame from four split line edges, checks every
    panel in layout.panels, detects page-clipped frames, skips G2 for 3D, and
    converts axis-aligned PDF quads;
15. the four advanced templates render their fixture and pass measure (3D
    surface, 3D bars, panels, patterns), with panel snapshots per panel;
16. finalize.py refuses a workspace with a missing preflight/defects/plan or
    an empty visual_check.md, and promotes a chosen PDF to build/out.pdf;
17. a structured plan can declare a boxed ``panel_label`` element: preflight
    accepts it (no "hand/template only" WARN), the generated script uses
    ``fig.text(position=..., offset=...)``, G4 measures the text corner, and a
    wrong offset_cm is a FAIL.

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
PLAN_RENDER = SKILLS / "gmt_plot-plan" / "scripts" / "render_plan.py"
MEASURE = SKILLS / "gmt_plot-verify" / "scripts" / "measure.py"
SKELETON = SKILLS / "gmt_plot-plot" / "references" / "handwritten_skeleton.py"
OGR = SKILLS / "gmt_plot-plot" / "scripts" / "ogr_gmt.py"
PREPARE_REVIEW = SKILLS / "gmt_plot-compare" / "scripts" / "prepare_review.py"
VALIDATE_REVIEW = SKILLS / "gmt_plot-compare" / "scripts" / "validate_review.py"
FINALIZE = SKILLS / "gmt_plot-pipeline" / "scripts" / "finalize.py"
TEMPLATES = SKILLS / "gmt_plot-plot" / "references" / "templates"


def run(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def load_renderer():
    spec = importlib.util.spec_from_file_location("render_figure_contract", RENDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_plain_frame():
    bad = []
    for script in sorted((ROOT / "test").glob("*/build/plot.py")):
        text = script.read_text()
        if "MAP_FRAME_TYPE='plain'" not in text:
            bad.append(str(script.relative_to(ROOT)))
    return bad, f"{len(list((ROOT / 'test').glob('*/build/plot.py')))} scripts"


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
        extent = None
        sub = [l for l in plan.get("layers", [])
               if isinstance(l, dict) and l.get("type") == "subplot"]
        if sub:
            rows, cols, gx, gy = renderer.panel_grid(
                sub[0], plan.get("layout") or {})
            extent = (0.0, 0.0, cols * fw + (cols - 1) * gx,
                      rows * fh + (rows - 1) * gy)
        want_media, _, want_page, _ = renderer.page_layout(plan, fw, fh, extent)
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
        low = index.get("lowres")
        if not isinstance(low, dict):
            bad.append(f"{name}: missing preview lowres entry (30 dpi self-check)")
        else:
            for key in ("contact", "final"):
                fname = low.get(key)
                if not fname or not (pdir / fname).exists():
                    bad.append(f"{name}: missing lowres {key}")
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


def minimal_plan():
    """The smallest legal non-structured plan (R20 contract)."""
    return {
        "case": "contract_handwritten",
        "render_mode": "handwritten",
        "figure": {"page_cm": [13.0, 7.0], "base_font_pt": 8,
                   "font_sizes": [9]},
        "map": {"region": [0, 10, 0, 1], "projection": "X10c/4c",
                "frame_cm": [10.0, 4.0]},
        "layout": {"panels": {"rows": 1, "cols": 1, "gap_cm": 0}},
        "acceptance": [{"id": "A1", "text": "single frame",
                        "check": {"type": "visual"}}],
    }


def check_preflight_contract():
    """Default JSON artifact + R20 plan contract for every render route."""
    errs = []
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td)

        # 1. Default report path: `preflight.py plan.json` must leave a
        #    preflight.json next to the plan, because finalize.py reads it.
        (p / "plan.json").write_text(json.dumps(raw_plan()))
        r = run([sys.executable, str(PREFLIGHT), "plan.json"], td)
        if r.returncode != 0 or not (p / "preflight.json").exists():
            errs.append(f"default preflight.json missing: exit {r.returncode}")
        else:
            report = json.loads((p / "preflight.json").read_text())
            if report.get("fail"):
                errs.append(f"default report says {report['fail']} FAIL")

        # 2. A plan with only prose is not a plan.
        empty = {"figure": {}, "map": {"frame_cm": [10.0, 8.0]},
                 "layers": [], "elements": []}
        (p / "empty.json").write_text(json.dumps(empty))
        r = run([sys.executable, str(PREFLIGHT), "empty.json", "--no-json"], td)
        if r.returncode != 1 or "R20" not in r.stdout:
            errs.append(f"empty plan not rejected by R20: exit {r.returncode}")

        # 3. Handwritten plan: legal only with frame_cm (or perspective).
        plan = minimal_plan()
        (p / "hand.json").write_text(json.dumps(plan))
        r = run([sys.executable, str(PREFLIGHT), "hand.json", "--no-json"], td)
        if r.returncode != 0:
            errs.append(f"minimal handwritten plan rejected: {r.stdout[-300:]}")
        plan["map"].pop("frame_cm")
        (p / "hand.json").write_text(json.dumps(plan))
        r = run([sys.executable, str(PREFLIGHT), "hand.json", "--no-json"], td)
        if r.returncode != 1 or "R20" not in r.stdout:
            errs.append("handwritten plan without frame/perspective passed")

        # 4. 3D: perspective replaces frame_cm.
        plan = minimal_plan()
        plan["render_mode"] = "template"
        plan["map"] = {"region": [0, 1, 0, 1, 0, 1],
                       "perspective": [200, 30]}
        (p / "3d.json").write_text(json.dumps(plan))
        r = run([sys.executable, str(PREFLIGHT), "3d.json", "--no-json"], td)
        if r.returncode != 0:
            errs.append(f"3D plan with perspective rejected: {r.stdout[-300:]}")

        # 5. Unknown render mode and malformed panels/font_sizes.
        plan = minimal_plan()
        plan["render_mode"] = "magic"
        (p / "bad.json").write_text(json.dumps(plan))
        r = run([sys.executable, str(PREFLIGHT), "bad.json", "--no-json"], td)
        if r.returncode != 1 or "R20" not in r.stdout:
            errs.append("unknown render_mode accepted")

        plan = minimal_plan()
        plan["layout"]["panels"]["rows"] = 0
        (p / "bad.json").write_text(json.dumps(plan))
        r = run([sys.executable, str(PREFLIGHT), "bad.json", "--no-json"], td)
        if r.returncode != 1 or "R20" not in r.stdout:
            errs.append("layout.panels.rows=0 accepted")

        plan = minimal_plan()
        plan["figure"]["font_sizes"] = [8, "big"]
        (p / "bad.json").write_text(json.dumps(plan))
        r = run([sys.executable, str(PREFLIGHT), "bad.json", "--no-json"], td)
        if r.returncode != 1 or "R10" not in r.stdout:
            errs.append("non-numeric figure.font_sizes accepted")

        # 6. Unknown top-level keys are a WARN, not a silent no-op.
        plan = minimal_plan()
        plan["subplot_magic"] = True
        (p / "warn.json").write_text(json.dumps(plan))
        r = run([sys.executable, str(PREFLIGHT), "warn.json", "--no-json"], td)
        if r.returncode != 0 or "R20" not in r.stdout or "WARN" not in r.stdout:
            errs.append(f"unknown plan key not warned: exit {r.returncode}")
    return errs, "plan contract + default JSON"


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
            text = (p / "build" / "plot.py").read_text()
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
    """Skeleton is a standalone deliverable; the plan is design provenance."""
    errs = []
    with tempfile.TemporaryDirectory() as td:
        build = pathlib.Path(td) / "build"
        build.mkdir()
        shutil.copy2(SKELETON, build / "plot.py")

        # Deliverable rule: the script must render with plan.json absent.
        r = run([sys.executable, str(build / "plot.py")], td)
        if r.returncode != 0:
            return [f"skeleton is not standalone: {r.stderr[-300:]}"], "skeleton"
        if not (build / "out.pdf").exists():
            errs.append("skeleton did not write out.pdf without a plan")

        manifest = json.loads((build / "manifest.json").read_text())
        if not manifest.get("plan"):
            errs.append("skeleton manifest.plan is null (provenance lost)")

        # The plan is still the measurement contract; write it after rendering.
        (pathlib.Path(td) / "plan.json").write_text(json.dumps(minimal_plan()))
        r = run([sys.executable, str(MEASURE),
                 "--manifest", "build/manifest.json",
                 "--out", "build/defects.json"], td)
        if r.returncode != 0:
            errs.append(f"measure rejected the skeleton: {r.stdout[-300:]}")
        else:
            d = json.loads((build / "defects.json").read_text())
            if d["fail"]:
                errs.append(f"skeleton has FAIL defects: {d['defects']}")
    return errs, "standalone skeleton + plan"


def check_quad_frame():
    """Axis-aligned PDF quads count as frames; rotated ones do not."""
    spec = importlib.util.spec_from_file_location("measure_contract", MEASURE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class Pt:
        def __init__(self, x, y):
            self.x, self.y = x, y

    class Quad:
        def __init__(self, pts):
            self.ul, self.ur, self.ll, self.lr = (Pt(*v) for v in pts)

    errs = []
    rect = mod._quad_as_rect(("qu", Quad([(10, 20), (110, 20),
                                          (10, 80), (110, 80)])))
    if rect != (10, 20, 110, 80):
        errs.append(f"axis-aligned quad -> {rect}")

    tilted = mod._quad_as_rect(("qu", Quad([(10, 20), (110, 30),
                                            (5, 80), (105, 90)])))
    if tilted is not None:
        errs.append(f"tilted quad accepted as rect: {tilted}")

    plan = {"map": {"perspective": [200, 30]}}
    if not mod._plan_3d(plan):
        errs.append("_plan_3d missed map.perspective")
    if mod._plan_3d({"map": {"frame_cm": [10, 8]}}):
        errs.append("_plan_3d fired on a 2D plan")
    return errs, "qu/3D helpers"


def legend_el(eid="legend", anchor="BR", offset=(-0.4, 0.4),
              size=(4.0, 1.4), n=3, **extra):
    el = {"id": eid, "type": "legend", "anchor": anchor,
          "offset_cm": list(offset), "size_cm": list(size),
          "items": [{"symbol": "c", "size_cm": 0.25, "fill": fill,
                     "text": f"item{i}"}
                    for i, fill in enumerate(("red", "green", "blue")[:n])]}
    el.update(extra)
    return el


def policy_plan():
    """A 14x10cm frame: wide enough for a deliberate 10.5cm legend."""
    plan = raw_plan()
    plan["figure"].update({"width_cm": 16.0, "page_margin_cm": 1.0})
    plan["map"].update({"projection": "X14c/10c", "frame_cm": [14.0, 10.0]})
    plan["layers"][0]["code"] = (
        "fig.basemap(region=[0, 10, 0, 10], "
        "projection='X14c/10c', frame=['af', 'WSne'])")
    return plan


def check_preflight_policy():
    """Style is WARN; an undeclared overlap stays FAIL; relation is the whitelist."""
    errs = []
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td) / "plan.json"

        # A 10.5cm legend is a journal-style deviation, not a broken plan.
        plan = policy_plan()
        plan["elements"] = [legend_el("legend_big", size=(10.5, 4.09))]
        p.write_text(json.dumps(plan))
        r = run([sys.executable, str(PREFLIGHT), str(p)], td)
        if r.returncode != 0 or "R4" not in r.stdout or "WARN" not in r.stdout:
            errs.append(f"10.5cm legend not accepted as R4 WARN: exit "
                        f"{r.returncode}\n{r.stdout[-300:]}")

        # Two unrelated boxes on the same anchor overlap: hard error.
        plan = policy_plan()
        plan["elements"] = [legend_el("legend_age"),
                            legend_el("legend_rock")]
        p.write_text(json.dumps(plan))
        r = run([sys.executable, str(PREFLIGHT), str(p)], td)
        if r.returncode != 1 or "R5" not in r.stdout or "相交" not in r.stdout:
            errs.append(f"undeclared overlap not rejected: exit "
                        f"{r.returncode}\n{r.stdout[-300:]}")

        # Declaring the relation whitelists the pair.
        plan["relations"] = [{
            "id": "rock_above_age", "a": "legend_rock", "b": "legend_age",
            "type": "stacked", "side": "above", "align": "R",
            "gap_cm": [0.05, 0.15]}]
        p.write_text(json.dumps(plan))
        r = run([sys.executable, str(PREFLIGHT), str(p)], td)
        if r.returncode != 0 or "[FAIL]" in r.stdout:
            errs.append(f"declared relation not accepted: exit "
                        f"{r.returncode}\n{r.stdout[-300:]}")
    return errs, "preflight policy"


def relation_plan():
    return {
        "figure": {"width_cm": 12.0, "media": "auto",
                   "page_margin_cm": 1.5, "base_font_pt": 8},
        "map": {"region": [0, 10, 0, 10], "projection": "X10c/8c",
                "frame_cm": [10.0, 8.0], "color_layers": 0},
        "layers": [],
        "elements": [
            legend_el("legend_age"),
            legend_el("legend_rock", size=(3.0, 0.8), n=2,
                      items=[{"symbol": "r", "size_cm": 0.3, "fill": "gray",
                              "text": "Rock A"},
                             {"symbol": "r", "size_cm": 0.3, "fill": "black",
                              "text": "Rock B"}]),
        ],
        "relations": [{
            "id": "rock_above_age", "a": "legend_rock", "b": "legend_age",
            "type": "stacked", "side": "above", "align": "R",
            "gap_cm": [0.05, 0.15]}],
        "acceptance": [{
            "id": "A1", "text": "rock legend sits above the age legend",
            "check": {"type": "relation", "ref": "rock_above_age"}}],
    }


def check_relation_layout():
    """Renderer places by relation; G6 measures it and catches a wrong gap."""
    errs = []
    plan = relation_plan()
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td)
        (p / "plan.json").write_text(json.dumps(plan))
        r = run([sys.executable, str(RENDER), "plan.json", "--outdir", "build",
                 "--no-preview"], td)
        if r.returncode != 0:
            return [f"relation render failed: {r.stderr[-400:]}"], "relation render"
        text = (p / "build" / "plot.py").read_text()
        if "_stack_position('legend_rock', 'legend_age'" not in text:
            errs.append("legend not placed through _stack_position")

        r = run([sys.executable, str(MEASURE), "--manifest",
                 "build/manifest.json", "--out", "build/defects.json"], td)
        if r.returncode != 0:
            errs.append(f"measure rejected the relation render: {r.stdout[-300:]}")
        else:
            d = json.loads((p / "build" / "defects.json").read_text())
            if d["fail"]:
                errs.append(f"relation render has defects: {d['defects']}")

        # Same manifest, deliberately wrong expectation: G6 must fire and
        # carry the acceptance id.
        bad = json.loads(json.dumps(plan))
        bad["relations"][0]["gap_cm"] = [3.0, 3.2]
        (p / "bad_plan.json").write_text(json.dumps(bad))
        r = run([sys.executable, str(MEASURE), "--manifest",
                 "build/manifest.json", "--plan", "bad_plan.json",
                 "--out", "build/bad.json"], td)
        d = json.loads((p / "build" / "bad.json").read_text())
        g6 = [x for x in d["defects"] if x["rule"] == "G6"]
        if r.returncode != 1 or not g6:
            errs.append("G6 did not catch a wrong relation gap")
        elif "A1" not in (g6[0].get("acceptance") or []):
            errs.append(f"G6 defect missing acceptance id: {g6[0]}")
    return errs, "relation render + G6"


def check_panel_label():
    """panel_label: emitted as -F+c text, measured by G4, wrong offset fails."""
    errs = []
    plan = raw_plan()
    plan["render_mode"] = "structured"
    plan["figure"]["panel_label_pt"] = 10.5
    plan["elements"] = [{"id": "tag_a", "type": "panel_label", "text": "(a)",
                         "anchor": "TL", "offset_cm": [0.3, -0.3]}]
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td)
        (p / "plan.json").write_text(json.dumps(plan))
        r = run([sys.executable, str(PREFLIGHT), str(p / "plan.json"),
                 "--no-json"], td)
        if r.returncode != 0 or "[FAIL]" in r.stdout:
            errs.append(f"panel_label plan rejected by preflight: exit "
                        f"{r.returncode}\n{r.stdout[-300:]}")
        if "仅手写/模板路线支持" in r.stdout:
            errs.append("panel_label still reported as hand/template-only")

        r = run([sys.executable, str(RENDER), "plan.json", "--outdir", "build",
                 "--no-preview"], td)
        if r.returncode != 0:
            return [f"panel_label render failed: {r.stderr[-400:]}"], "panel_label"
        text = (p / "build" / "plot.py").read_text()
        if ("fig.text(position='TL', offset=('0.3c', '-0.3c'), "
                "text='(a)'") not in text:
            errs.append("panel_label not emitted as fig.text(position/offset)")

        r = run([sys.executable, str(MEASURE), "--manifest",
                 "build/manifest.json", "--out", "build/defects.json"], td)
        d = json.loads((p / "build" / "defects.json").read_text())
        if r.returncode != 0 or d["fail"]:
            errs.append(f"panel_label render has defects: {d['defects']}")

        # A tag 2cm away from the planned corner is drift, not style.
        bad = json.loads(json.dumps(plan))
        bad["elements"][0]["offset_cm"] = [2.0, -2.0]
        (p / "bad.json").write_text(json.dumps(bad))
        r = run([sys.executable, str(MEASURE), "--manifest",
                 "build/manifest.json", "--plan", "bad.json",
                 "--out", "build/bad.json"], td)
        d = json.loads((p / "build" / "bad.json").read_text())
        if r.returncode != 1 or not any(
                x["rule"] == "G4" and x.get("element") == "tag_a"
                for x in d["defects"]):
            errs.append("G4 did not catch a wrong panel_label offset")
    return errs, "panel_label + G4"


def check_legend_internal():
    """T3: text drawn through the swatches is a FAIL, not a silent overlap."""
    plan = relation_plan()
    plan.pop("relations")
    plan.pop("acceptance")
    plan["elements"] = [legend_el("legend_bad", anchor="TR",
                                  offset=(-0.4, -0.4), text_gap_cm=0.02)]
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td)
        (p / "plan.json").write_text(json.dumps(plan))
        r = run([sys.executable, str(RENDER), "plan.json", "--outdir", "build",
                 "--no-preview"], td)
        if r.returncode != 0:
            return [f"bad legend render failed: {r.stderr[-300:]}"], "T3"
        r = run([sys.executable, str(MEASURE), "--manifest",
                 "build/manifest.json", "--out", "build/defects.json"], td)
        d = json.loads((p / "build" / "defects.json").read_text())
        if r.returncode != 1 or not any(x["rule"] == "T3" for x in d["defects"]):
            return ["T3 did not catch text overlapping swatches"], "T3"
    return [], "T3 legend internals"


def check_categorical():
    """OGR/GMT -> audited, coloured `> -G` segments; script is self-explaining."""
    errs = []
    data = ("# @NAREA|PERIMETER|TYPE|GLG|GEN_GLG\n"
            "# FEATURE_DATA\n"
            ">\n# @D1|1|A|A|A\n0 0\n4 0\n4 4\n0 4\n"
            ">\n# @D1|1|B|B|B\n6 0\n9 0\n9 3\n6 3\n")
    cpt = "A 255/0/0 ; Alpha\nB 0/0/255 ; Beta\n"
    plan = raw_plan()
    plan["map"]["color_layers"] = 1
    plan["layers"] = [{"id": "geol", "type": "categorical", "data": "geo.gmt",
                       "cpt": "cats.cpt", "category_field": "TYPE",
                       "pen": "0.2p,black"}]
    plan["elements"] = [legend_el("legend_cat")]
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td)
        (p / "geo.gmt").write_text(data)
        (p / "cats.cpt").write_text(cpt)
        (p / "plan.json").write_text(json.dumps(plan))

        r = run([sys.executable, str(OGR), "geo.gmt", "--cpt", "cats.cpt",
                 "--field", "TYPE", "--json", "audit.json"], td)
        info = json.loads((p / "audit.json").read_text())
        if r.returncode != 0 or info["rings"] != 2 or info["unresolved"]:
            errs.append(f"audit: exit {r.returncode}, info={info}")

        r = run([sys.executable, str(RENDER), "plan.json", "--outdir", "build",
                 "--no-preview"], td)
        if r.returncode != 0:
            return errs + [f"categorical render failed: {r.stderr[-400:]}"], "categorical"
        converted = (p / "build" / "data" / "geol_categories.gmt").read_text()
        for colour in ("> -G255/0/0", "> -G0/0/255"):
            if colour not in converted:
                errs.append(f"converted polygons missing {colour!r}")
        script = (p / "build" / "plot.py").read_text()
        for phrase in ("# categories: 2", "# CPT:", "# --- layer geol",
                       "anchor=", "size_cm=", "offset_cm=", "crop=False"):
            if phrase not in script:
                errs.append(f"generated script lacks {phrase!r}")
    return errs, "categorical + comments"


def check_optional_review():
    """Review packet is deterministic; validator normalises model JSON."""
    errs = []
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td)
        plan = raw_plan()
        (p / "plan.json").write_text(json.dumps(plan))
        (p / "request.md").write_text(
            "Draw a 10x8 cm map titled 'contract review fixture'.\n")
        (p / "defects.json").write_text(json.dumps(
            {"fail": 0, "warn": 0, "defects": []}))

        r = run([sys.executable, str(RENDER), "plan.json", "--outdir", "build",
                 "--no-preview"], td)
        if r.returncode != 0:
            return [f"review fixture render failed: {r.stderr[-300:]}"], "review packet"
        r = run([sys.executable, str(PREPARE_REVIEW),
                 "--manifest", "build/manifest.json", "--plan", "plan.json",
                 "--request", "request.md", "--defects", "defects.json",
                 "--outdir", "build/review"], td)
        if r.returncode != 0:
            return [f"prepare_review failed: {r.stderr[-400:]}"], "review packet"
        review = p / "build" / "review"
        png = review / "final.png"
        if not png.exists() or png.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
            errs.append("final.png missing or not a PNG")
        packet = (review / "review_packet.md").read_text()
        for phrase in ("contract review fixture", "base(raw)",
                       "review_model.json", "findings", "measure.py"):
            if phrase not in packet:
                errs.append(f"review packet lacks {phrase!r}")
        meta = json.loads((review / "review_meta.json").read_text())
        if not pathlib.Path(meta["final_png"]).exists():
            errs.append("review_meta points at a missing PNG")

        good = {
            "verdict": "pass",
            "summary": "layout is readable; one annotation could be clearer",
            "scores": {k: 4 for k in
                       ("geographic_accuracy", "data_presentation",
                        "annotation_completeness", "layout_aesthetics",
                        "requirement_consistency", "technical_quality")},
            "findings": [{
                "id": "R1", "severity": "warning", "dimension": "annotation",
                "message": "the title does not state the data source",
                "evidence": "top edge of final.png",
                "suggestion": "add a source note",
                "confidence": 0.8,
            }],
        }
        (review / "review_model.json").write_text(json.dumps(good))
        r = run([sys.executable, str(VALIDATE_REVIEW),
                 "build/review/review_model.json", "--out",
                 "build/review/review_findings.json"], td)
        if r.returncode != 0:
            errs.append(f"validator rejected a valid review: {r.stdout[-300:]}")
        else:
            out = json.loads((review / "review_findings.json").read_text())
            if out["verdict"] != "warn" or out["counts"]["warn"] != 1:
                errs.append(f"validator did not normalise verdict: {out['counts']}")
            if out["findings"][0]["severity"] != "warn":
                errs.append("severity alias 'warning' not normalised")

        bad = {"verdict": "fail", "findings": [{"severity": "fail",
                                                "dimension": "content"}]}
        (review / "bad.json").write_text(json.dumps(bad))
        r = run([sys.executable, str(VALIDATE_REVIEW), "build/review/bad.json"],
                td)
        if r.returncode != 1:
            errs.append(f"validator accepted a finding without a message: {r.returncode}")

        # A model cannot declare "pass" while listing a fail finding.
        (review / "liar.json").write_text(json.dumps({
            "verdict": "pass", "findings": [{
                "severity": "fail", "dimension": "content",
                "message": "wrong region"}]}))
        r = run([sys.executable, str(VALIDATE_REVIEW), "build/review/liar.json",
                 "--out", "build/review/liar_findings.json"], td)
        out = json.loads((review / "liar_findings.json").read_text())
        if r.returncode != 0 or out["verdict"] != "fail":
            errs.append(f"validator did not recompute verdict: {out.get('verdict')}")
    return errs, "optional review"


def _template_case(td, template, plan, files=None, edit=None):
    """Materialise one template fixture; return (workspace, render result)."""
    root = pathlib.Path(td)
    build = root / "build"
    build.mkdir()
    (root / "plan.json").write_text(json.dumps(plan))
    for name, text in (files or {}).items():
        (root / name).write_text(text)
    text = (TEMPLATES / template).read_text()
    if edit:
        text = edit(text)
    (build / "plot.py").write_text(text)
    r = run([sys.executable, str(build / "plot.py")], td)
    return root, r


def _measure_case(td):
    r = run([sys.executable, str(MEASURE),
             "--manifest", "build/manifest.json",
             "--out", "build/defects.json"], td)
    defects = {}
    out = pathlib.Path(td) / "build" / "defects.json"
    if out.exists():
        defects = json.loads(out.read_text())
    return r, defects


def check_templates():
    """Every advanced template renders its fixture and passes measure."""
    errs = []
    for path in sorted(TEMPLATES.glob("*.py")):
        text = path.read_text()
        try:
            compile(text, str(path), "exec")
        except SyntaxError as exc:
            errs.append(f"{path.name}: {exc}")
        if "PLAN.read_text" in text or "json.loads(PLAN" in text:
            errs.append(f"{path.name}: template reads plan.json at runtime")

    # Deliverable smoke test: one template must render with no plan.json.
    with tempfile.TemporaryDirectory() as td:
        build = pathlib.Path(td) / "build"
        build.mkdir()
        (pathlib.Path(td) / "bars.txt").write_text(
            "1 1 3 0.5\n2 2 5 0.5\n3 1 4 0.5\n")
        shutil.copy2(TEMPLATES / "template_3d_bars.py",
                     build / "plot.py")
        r = run([sys.executable, str(build / "plot.py")], td)
        if r.returncode != 0 or not (build / "out.pdf").exists():
            errs.append(f"template is not standalone: {r.stderr[-300:]}")

    page3d = [16.0, 10.5]
    acceptance = [{"id": "A1", "text": "viewpoint readable",
                   "check": {"type": "visual"}}]

    # --- 3D bars: no grid fixture needed -------------------------------
    with tempfile.TemporaryDirectory() as td:
        plan = {
            "case": "tpl_bars", "render_mode": "template",
            "figure": {"page_cm": page3d, "base_font_pt": 8},
            "map": {"perspective": [200, 25], "region": [0, 7, 0, 5, 0, 8]},
            "layout": {"panels": {"rows": 1, "cols": 1, "gap_cm": 0}},
            "acceptance": acceptance,
        }
        data = "1 1 3 0.5\n2 2 5 0.5\n3 1 4 0.5\n4 3 6 0.5\n5 2 2 0.5\n"
        root, r = _template_case(td, "template_3d_bars.py", plan,
                                 {"bars.txt": data})
        if r.returncode != 0:
            errs.append(f"3D bars render: {r.stderr[-300:]}")
        else:
            r, d = _measure_case(td)
            if r.returncode != 0 or d.get("fail"):
                errs.append(f"3D bars measure: {d.get('defects')}")
            if any(x["rule"] == "T1" for x in d.get("defects", [])):
                errs.append("3D bars T1 did not accept GMT's 3D font scaling")

    # --- 3D surface with drape -----------------------------------------
    with tempfile.TemporaryDirectory() as td:
        for name, expr in (("relief.nc", ["X", "100", "MUL", "Y", "100",
                                          "MUL", "ADD"]),
                           ("drape.nc", ["X", "255", "MUL"])):
            rr = subprocess.run(["gmt", "grdmath", "-R0/1/0/1", "-I0.05",
                                 *expr, "=", name], cwd=td,
                                capture_output=True, text=True)
            if rr.returncode != 0:
                return errs + [f"grdmath fixture: {rr.stderr[-200:]}"], "templates"
        plan = {
            "case": "tpl_surface", "render_mode": "template",
            "figure": {"page_cm": page3d, "base_font_pt": 8},
            "map": {"perspective": [200, 30], "region": [0, 1, 0, 1, 0, 250]},
            "layout": {"panels": {"rows": 1, "cols": 1, "gap_cm": 0}},
            "acceptance": acceptance,
        }

        def edit(text):
            text = text.replace("REGION = None", "REGION = [0, 1, 0, 1, 0, 250]")
            text = text.replace('DRAPE = None', 'DRAPE = "drape.nc"')
            return text.replace("SHADING = True", "SHADING = False")

        root, r = _template_case(td, "template_3d_surface.py", plan, edit=edit)
        if r.returncode != 0:
            errs.append(f"3D surface render: {r.stderr[-300:]}")
        else:
            manifest = json.loads((root / "build" / "manifest.json").read_text())
            if not manifest.get("plan"):
                errs.append("3D surface manifest.plan is null")
            r, d = _measure_case(td)
            if r.returncode != 0 or d.get("fail"):
                errs.append(f"3D surface measure: {d.get('defects')}")

    # --- panels: exact gaps and one snapshot per panel -----------------
    with tempfile.TemporaryDirectory() as td:
        plan = {
            "case": "tpl_panels", "render_mode": "template",
            "figure": {"page_cm": [14.0, 8.0], "base_font_pt": 8,
                       "font_sizes": [9, 10]},
            "map": {"region": [0, 1, 0, 1], "projection": "X5c/4c",
                    "frame_cm": [5.0, 4.0]},
            "layout": {"panels": {"rows": 1, "cols": 2, "gap_cm": 0.6}},
            "acceptance": acceptance,
        }

        def edit(text):
            start = text.index("PANELS = [")
            end = text.index("\nROWS =", start)
            block = ('PANELS = [\n'
                     '    {"region": [0, 1, 0, 1], "title": "(a)"},\n'
                     '    {"region": [0, 1, 0, 1], "title": "(b)"},\n'
                     ']')
            text = text[:start] + block + text[end:]
            # CONFIG must mirror plan: gap 0.6cm and page 14x8cm.
            text = text.replace("GAP_CM = 0.3", "GAP_CM = 0.6")
            text = text.replace("PAGE_W, PAGE_H = 15.0, 11.0",
                                "PAGE_W, PAGE_H = 14.0, 8.0")
            return text.replace('MAIN_TITLE = ""',
                                'MAIN_TITLE = "Panel comparison"')

        root, r = _template_case(td, "template_panels.py", plan, edit=edit)
        if r.returncode != 0:
            errs.append(f"panels render: {r.stderr[-300:]}")
        else:
            manifest = json.loads((root / "build" / "manifest.json").read_text())
            ids = [s["id"] for s in manifest.get("steps", [])]
            if ids != ["title", "panel_1", "panel_2"]:
                errs.append(f"panels snapshots: {ids}")
            r, d = _measure_case(td)
            if r.returncode != 0 or d.get("fail"):
                errs.append(f"panels measure: {d.get('defects')}")

    # --- shared colorbar across two panels -----------------------------
    with tempfile.TemporaryDirectory() as td:
        plan = {
            "case": "tpl_shared", "render_mode": "template",
            "figure": {"page_cm": [15.0, 11.0], "base_font_pt": 8,
                       "font_sizes": [8, 9, 10]},
            "map": {"region": [0, 1, 0, 1], "projection": "X5c/4c",
                    "frame_cm": [5.0, 4.0]},
            "layout": {"panels": {"rows": 1, "cols": 2, "gap_cm": 0.6}},
            "elements": [{"id": "cbar", "type": "colorbar", "on": True,
                          "anchor": "BC", "offset_cm": [0.0, 5.7],
                          "size_cm": [8.0, 0.35], "shared": True,
                          "label": "Elevation (m)"}],
            "acceptance": acceptance,
        }

        def edit(text):
            start = text.index("PANELS = [")
            end = text.index("\nROWS =", start)
            text = text[:start] + (
                'PANELS = [\n'
                '    {"region": [0, 1, 0, 1], "title": "(a)"},\n'
                '    {"region": [0, 1, 0, 1], "title": "(b)"},\n'
                ']') + text[end:]
            text = text.replace("GAP_CM = 0.3", "GAP_CM = 0.6")
            start = text.index("SHARED_COLORBARS = [")
            end = text.index("\n# ========================================================================",
                             start)
            return text[:start] + (
                'SHARED_COLORBARS = [\n'
                '    {"cmap": "geo", "x": 6.8, "y": 7.2, "length": 8.0,\n'
                '     "width": 0.35, "horizontal": True, "anchor": "BC",\n'
                '     "frame": ["a1000", "+lElevation (m)"], "nan": True},\n'
                ']') + text[end:]

        root, r = _template_case(td, "template_panels.py", plan, edit=edit)
        if r.returncode != 0:
            errs.append(f"shared colorbar render: {r.stderr[-300:]}")
        else:
            r, d = _measure_case(td)
            if r.returncode != 0 or d.get("fail"):
                errs.append(f"shared colorbar measure: {d.get('defects')}")
            if any(x["rule"] == "G3" for x in d.get("defects", [])):
                errs.append("shared colorbar G3 did not use the layout frame")

    # --- XY panels: log axes, bands, error bars, shared labels, legend ---
    with tempfile.TemporaryDirectory() as td:
        plan = {
            "case": "tpl_xy", "render_mode": "template",
            "figure": {"page_cm": [14.0, 12.0], "base_font_pt": 8,
                       "font_sizes": [8, 9, 10]},
            "map": {"region": [0, 10, 0, 5], "projection": "X5c/3.6c",
                    "frame_cm": [5.0, 3.6]},
            "layout": {"panels": {"rows": 2, "cols": 2,
                                  "gap_cm": [0.5, 0.6]}},
            "acceptance": acceptance,
        }
        root, r = _template_case(td, "template_xy_panels.py", plan)
        if r.returncode != 0:
            errs.append(f"XY panels render: {r.stderr[-300:]}")
        else:
            r, d = _measure_case(td)
            if r.returncode != 0 or d.get("fail"):
                errs.append(f"XY panels measure: {d.get('defects')}")

    # --- clipped raster: mask + top colorbar + note box -----------------
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)
        rr = subprocess.run(
            ["gmt", "grdmath", "-R-10/10/30/45", "-I0.2", "X", "100", "MUL",
             "Y", "100", "MUL", "ADD", "=", "topo.nc"],
            cwd=td, capture_output=True, text=True)
        if rr.returncode != 0:
            return errs + [f"clipped fixture: {rr.stderr[-200:]}"], "templates"
        plan = {
            "case": "tpl_clip", "render_mode": "template",
            "figure": {"page_cm": [15.0, 11.0], "base_font_pt": 8,
                       "font_sizes": [7.5, 8, 10]},
            "map": {"region": [-10, 10, 30, 45], "frame_cm": [10.0, 7.0]},
            "layout": {"panels": {"rows": 1, "cols": 1, "gap_cm": 0}},
            "elements": [{"id": "cbar", "type": "colorbar", "on": True,
                          "anchor": "BC", "offset_cm": [0.0, 0.75],
                          "size_cm": [8.0, 0.35]}],
            "acceptance": acceptance,
        }
        poly = "> \n-8 32\n8 32\n8 43\n-8 43\n-8 32\n"

        def edit(text):
            text = text.replace("LAND_ONLY = True", "LAND_ONLY = False")
            text = text.replace("CLIP_POLY = None", 'CLIP_POLY = "poly.txt"')
            text = text.replace('TITLE = ""', 'TITLE = "Clipped relief"')
            return text.replace('NOTE = ""', 'NOTE = "Masked land\\nNaN outside"')

        root, r = _template_case(td, "template_clipped_image.py", plan,
                                 {"poly.txt": poly}, edit=edit)
        if r.returncode != 0:
            errs.append(f"clipped raster render: {r.stderr[-300:]}")
        else:
            r, d = _measure_case(td)
            if r.returncode != 0 or d.get("fail"):
                errs.append(f"clipped raster measure: {d.get('defects')}")

    # --- patterns + legend ---------------------------------------------
    with tempfile.TemporaryDirectory() as td:
        plan = {
            "case": "tpl_patterns", "render_mode": "template",
            "figure": {"page_cm": [13.0, 10.0], "base_font_pt": 8},
            "map": {"region": [0, 10, 0, 10], "projection": "X9c/7c",
                    "frame_cm": [9.0, 7.0]},
            "layout": {"panels": {"rows": 1, "cols": 1, "gap_cm": 0}},
            "acceptance": acceptance,
        }
        poly = "> \n2 2\n5 2\n5 5\n2 5\n2 2\n"
        root, r = _template_case(
            td, "template_patterns.py", plan,
            {"units_a.txt": poly, "units_b.txt": poly.replace("2", "6"),
             "units_c.txt": poly.replace("2", "3")})
        if r.returncode != 0:
            errs.append(f"patterns render: {r.stderr[-300:]}")
        else:
            r, d = _measure_case(td)
            if r.returncode != 0 or d.get("fail"):
                errs.append(f"patterns measure: {d.get('defects')}")
    return errs, "advanced templates"


def check_finalize():
    """finalize.py is a hard delivery gate and can promote a prototype."""
    errs = []
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td)
        plan = raw_plan()
        plan["acceptance"] = [
            {"id": "A1", "text": "frame and text are legible",
             "check": {"type": "visual"}},
        ]
        (p / "plan.json").write_text(json.dumps(plan))

        r = run([sys.executable, str(RENDER), "plan.json", "--outdir", "build",
                 "--no-preview"], td)
        if r.returncode != 0:
            return [f"finalize fixture render: {r.stderr[-300:]}"], "finalize"
        r = run([sys.executable, str(PLAN_RENDER), "plan.json"], td)
        if r.returncode != 0:
            return [f"finalize fixture plan.md: {r.stderr[-300:]}"], "finalize"

        r = run([sys.executable, str(PREFLIGHT), "plan.json"], td)
        if r.returncode != 0:
            errs.append(f"finalize fixture preflight: {r.stdout[-200:]}")
        r, d = _measure_case(td)
        if r.returncode != 0:
            errs.append(f"finalize fixture measure: {d.get('defects')}")
        (p / "build" / "visual_check.md").write_text(
            "Checked the rendered PDF: frame is 10x8cm, title legible, "
            "no element overlaps.\nA1: frame and text legible. PASS.\n")

        r = run([sys.executable, str(FINALIZE), "--workdir", "."], td)
        result = (p / "build" / "finalize.json")
        if r.returncode != 0 or not result.exists():
            errs.append(f"finalize rejected a complete workspace: "
                        f"{r.stdout[-400:]}")
        else:
            body = json.loads(result.read_text())
            if not body.get("ok"):
                errs.append(f"finalize.json not ok: {body['errors']}")

        # --rerun must use a clean copy: the structured script has no plan read.
        r = run([sys.executable, str(FINALIZE), "--workdir", ".", "--rerun"], td)
        if r.returncode != 0:
            errs.append(f"finalize --rerun rejected standalone plot.py: "
                        f"{r.stdout[-400:]}")

        # ... while a script that reads plan.json must fail the same check.
        (p / "build" / "plan_dep.py").write_text(
            "import json, pathlib, shutil\n"
            "OUT = pathlib.Path(__file__).resolve().parent\n"
            "plan = json.loads((OUT.parent / 'plan.json').read_text())\n"
            "shutil.copy2(OUT / 'out.pdf', OUT / 'rerun.pdf')\n"
            "# savefig crop=False: this fixture only tests plan independence\n")
        r = run([sys.executable, str(FINALIZE), "--workdir", ".",
                 "--script", "build/plan_dep.py", "--rerun",
                 "--json", "build/finalize_dep.json"], td)
        if r.returncode != 1 or "script.rerun" not in r.stdout:
            errs.append("finalize --rerun accepted a plan-dependent script")

        # Promote a prototype: build/out.pdf must stay the canonical name.
        shutil.copy2(p / "build" / "out.pdf", p / "build" / "proto2.pdf")
        r = run([sys.executable, str(FINALIZE), "--workdir", ".",
                 "--promote", "build/proto2.pdf"], td)
        manifest = json.loads((p / "build" / "manifest.json").read_text())
        if r.returncode != 0 or not manifest.get("promoted_from"):
            errs.append("finalize --promote did not update the manifest")
        elif pathlib.Path(manifest["final"]).name != "out.pdf":
            errs.append(f"promoted final is {manifest['final']}")

        # Missing preflight.json is a blocker.
        (p / "preflight.json").unlink()
        r = run([sys.executable, str(FINALIZE), "--workdir", "."], td)
        if r.returncode != 1:
            errs.append("finalize accepted a missing preflight.json")
        run([sys.executable, str(PREFLIGHT), "plan.json"], td)

        # plan.md (human-readable view) is part of the delivery record.
        (p / "plan.md").unlink()
        r = run([sys.executable, str(FINALIZE), "--workdir", "."], td)
        if r.returncode != 1:
            errs.append("finalize accepted a missing plan.md")
        run([sys.executable, str(PLAN_RENDER), "plan.json"], td)

        # Empty visual_check.md is a blocker.
        (p / "build" / "visual_check.md").write_text(" ")
        r = run([sys.executable, str(FINALIZE), "--workdir", "."], td)
        if r.returncode != 1:
            errs.append("finalize accepted an empty visual_check.md")

        # A visual acceptance item must be checked off by id with a verdict.
        (p / "build" / "visual_check.md").write_text(
            "checked: fine, no overlap\n")
        r = run([sys.executable, str(FINALIZE), "--workdir", "."], td)
        if r.returncode != 1 or "acceptance" not in r.stdout:
            errs.append("finalize accepted a visual acceptance item "
                        "without an id checkoff")
        (p / "build" / "visual_check.md").write_text("A1: not good. FAIL\n")
        r = run([sys.executable, str(FINALIZE), "--workdir", "."], td)
        if r.returncode != 1:
            errs.append("finalize accepted a FAIL visual acceptance item")
        (p / "build" / "visual_check.md").write_text(
            "checked: fine, no overlap\nA1: frame and text legible. PASS.\n")

        # A manifest without a plan is a blocker.
        manifest = json.loads((p / "build" / "manifest.json").read_text())
        manifest["plan"] = None
        (p / "build" / "manifest.json").write_text(json.dumps(manifest))
        r = run([sys.executable, str(FINALIZE), "--workdir", "."], td)
        if r.returncode != 1:
            errs.append("finalize accepted manifest.plan=null")
    return errs, "finalize gate"


def main():
    renderer = load_renderer()
    tests = [("plain frame", check_plain_frame()),
             ("auto page", check_auto_page(renderer)),
             ("fixed page", check_fixed_page(renderer)),
             ("CJK gate", check_cjk_gate()),
             ("previews", check_previews()),
             ("raw/lint", check_raw_and_lint()),
             ("skeleton", check_handwritten()),
             ("preflight contract", check_preflight_contract()),
             ("qu/3D helpers", check_quad_frame()),
             ("advanced templates", check_templates()),
             ("finalize gate", check_finalize()),
             ("preflight policy", check_preflight_policy()),
             ("relation layout", check_relation_layout()),
             ("panel label", check_panel_label()),
             ("legend internals", check_legend_internal()),
             ("categorical", check_categorical()),
             ("optional review", check_optional_review())]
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