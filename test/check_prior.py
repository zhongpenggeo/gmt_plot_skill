#!/usr/bin/env python3
"""Regression guard for the design-prior rules (preflight R21-R23).

The rules encode advice, not physics: projection family vs region size and
latitude, diverging-CPT symmetry, and log-axis lower bounds.  They are WARN-only
except for a projection string that has no GMT code, so this test asserts
"rule fires / does not fire", not the exact wording.

Two things are pinned here:
  * violation cases from the decision tables (Mercator global, polar, high
    latitude, oblique flag, asymmetric diverging CPT, log axis through 0);
  * every "recommended projection" row in references/projection-guide.md must
    pass its own rule.  If someone edits the guide to a projection the rule
    rejects, this test fails and the two stay in sync.

    python test/check_prior.py

Exit code 1 on any mismatch.
"""
import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PREFLIGHT = ROOT / ".claude" / "skills" / "gmt_plot-plan" / "scripts" / "preflight.py"
GUIDE = ROOT / ".claude" / "skills" / "gmt_plot-plan" / "references" / "projection-guide.md"
PRIOR_RULES = {"R21", "R22", "R23"}


def load_preflight():
    spec = importlib.util.spec_from_file_location("preflight_prior", PREFLIGHT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def plan(region, projection, **map_extra):
    m = {"region": list(region), "projection": projection,
         "frame_cm": [10.0, 8.0], "color_layers": 0}
    m.update(map_extra)
    return {
        "render_mode": "structured",
        "figure": {"width_cm": 12.0, "media": "auto", "base_font_pt": 8},
        "map": m,
        "layers": [{"id": "base", "type": "raw", "code": "fig.basemap()"}],
        "elements": [],
    }


def cpt_plan(base, rng, note=None):
    p = plan([0, 10, 0, 10], "X10c/8c", color_layers=1)
    spec = {"base": base, "range": rng}
    if note:
        spec["note"] = note
    p["layers"] = [{"id": "data", "type": "grdimage", "grid": "data.nc",
                    "cmap": spec}]
    p["elements"] = [{"id": "cbar", "type": "colorbar", "anchor": "MR",
                      "offset_cm": [0.8, 0.0], "size_cm": [0.35, 6.0],
                      "cpt": dict(spec), "label": "value"}]
    return p


# name, plan, rules that must fire (empty = must stay quiet)
CASES = [
    ("global Mercator", plan([-180, 180, -90, 90], "M12c"), {"R21"}),
    ("global Robinson", plan([-180, 180, -80, 80], "N12c"), set()),
    ("global Winkel", plan([-180, 180, -80, 80], "R12c"), set()),
    ("hemisphere Mercator", plan([-180, 0, -90, 90], "M12c"), {"R21"}),
    ("hemisphere azimuthal", plan([-180, 0, -90, 90], "E90/0/12c"), set()),
    ("polar Mercator", plan([-180, 180, 60, 90], "M12c"), {"R21"}),
    ("polar stereographic", plan([-180, 180, 60, 90], "S0/90/12c"), set()),
    ("high-lat Mercator", plan([0, 120, 50, 80], "M12c"), {"R21"}),
    ("oblique flag, no -JO", plan([40, 90, -10, 40], "M65/12c", oblique=True),
     {"R21"}),
    ("oblique Mercator", plan([40, 90, -10, 40], "Oa65/15/45/12c"), set()),
    ("projection_note waives R21",
     plan([-180, 180, -90, 90], "M12c", projection_note="journal convention"),
     set()),
    ("unparsable projection", plan([0, 10, 0, 10], "12c"), {"R21"}),
    ("cartesian skips R21", plan([-180, 180, -90, 90], "X10c/8c"), set()),
    ("diverging CPT not crossing 0", cpt_plan("seis", [0, 50, 10]), {"R22"}),
    ("diverging CPT symmetric", cpt_plan("seis", [-40, 40, 20]), set()),
    ("diverging CPT off centre", cpt_plan("polar", [-10, 50, 20]), {"R22"}),
    ("diverging CPT with note",
     cpt_plan("seis", [0, 700, 100], note="depth convention"), set()),
    ("sequential CPT", cpt_plan("geo", [0, 3000, 500]), set()),
    ("log x through 0", plan([0, 10, 1, 20], "X10cl/6c"), {"R23"}),
    ("log x positive", plan([0.1, 10, 1, 20], "X10cl/6c"), set()),
    ("log y through 0", plan([0.1, 10, 0, 20], "X5c/3.6cl"), {"R23"}),
    ("linear axes", plan([0, 10, 0, 20], "X5c/4c"), set()),
]

# Rows of "常见区域（全部实测）" in projection-guide.md.  Each recommended
# projection must pass its own decision rule; this is the regression fixture
# described by Projection Wizard's region → projection table.
GUIDE_ROWS = [
    ("global", [-180, 180, -80, 80], "N12c"),
    ("global equal-area", [-180, 180, -80, 80], "W12c"),
    ("east hemisphere", [-180, 0, -90, 90], "E90/0/12c"),
    ("east asia", [70, 150, 0, 60], "L105/25/20/50/12c"),
    ("china", [73, 135, 18, 54], "B105/25/25/47/12c"),
    ("south china sea", [105, 125, 0, 25], "M115/12c"),
    ("tibet", [75, 105, 25, 40], "L90/25/30/40/12c"),
    ("arctic", [-180, 180, 60, 90], "S0/90/12c"),
    ("antarctic", [-180, 180, -90, -60], "S0/-90/12c"),
    ("oblique ridge", [40, 90, -10, 40], "Oa65/15/45/12c"),
    ("south america", [-85, -35, -55, 12], "T-60/12c"),
    ("japan", [128, 146, 30, 46], "T137/12c"),
    ("cassini strip", [100, 110, 20, 40], "C105/30/8c"),
]


def fired(pf, plan_obj):
    report = pf.run(plan_obj)
    return {item["rule"] for item in report.items if item["rule"] in PRIOR_RULES}, report


def main():
    if not GUIDE.exists():
        print(f"missing guide: {GUIDE}")
        return 1
    pf = load_preflight()
    errors, checks = [], 0

    for name, plan_obj, expected in CASES:
        got, report = fired(pf, plan_obj)
        checks += 1
        if got != expected:
            errors.append(f"{name}: rules {sorted(got) or '-'} != "
                          f"{sorted(expected) or '-'}")
            for item in report.items:
                if item["rule"] in PRIOR_RULES:
                    errors.append(f"    {item['level']} {item['rule']}: "
                                  f"{item['message']}")

    for name, region, projection in GUIDE_ROWS:
        got, _ = fired(pf, plan(region, projection))
        checks += 1
        if got:
            errors.append(f"guide row {name!r} ({projection}) triggers "
                          f"{sorted(got)}; the guide and the rule disagree")

    # The unparsable projection is the only FAIL in this family.
    _, report = fired(pf, plan([0, 10, 0, 10], "12c"))
    if not any(i["rule"] == "R21" and i["level"] == "FAIL" for i in report.items):
        errors.append("unparsable projection should be R21 FAIL")

    for err in errors:
        print(f"FAIL {err}")
    print(f"priors: {'PASS' if not errors else 'FAIL'} "
          f"({checks} rule cases, {len(GUIDE_ROWS)} guide rows)")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())