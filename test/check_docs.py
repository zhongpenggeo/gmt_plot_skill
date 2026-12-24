#!/usr/bin/env python3
"""Doc ↔ checker consistency guard.

The colorbar size rules (R1 length, R2 thickness) once existed in three versions:
layout-guide said 0.65–0.85 / 0.2–0.4, preflight checked 0.60–0.80 / 0.25–0.45,
and the plan skill quoted a point value.  A user following the guide got a WARN.

This test derives the accepted interval from preflight's *behaviour* (scan
ratios/thicknesses, watch R1/R2), then requires both the preflight docstring
and references/layout-guide.md to state exactly that interval.

    python test/check_docs.py

Exit code 1 on any mismatch.
"""
import importlib.util
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PREFLIGHT = ROOT / ".claude" / "skills" / "gmt_plot-plan" / "scripts" / "preflight.py"
GUIDE = ROOT / ".claude" / "skills" / "gmt_plot-plan" / "references" / "layout-guide.md"


def load_preflight():
    spec = importlib.util.spec_from_file_location("preflight_docs", PREFLIGHT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def plan_with_bar(length_cm, thick_cm):
    return {
        "render_mode": "structured",
        "figure": {"width_cm": 12.0, "media": "auto", "base_font_pt": 8},
        "map": {"region": [0, 10, 0, 10], "projection": "X10c/8c",
                "frame_cm": [10.0, 8.0], "color_layers": 0},
        "layers": [{"id": "base", "type": "raw", "code": "fig.basemap()"}],
        "elements": [{"id": "cbar", "type": "colorbar", "anchor": "MR",
                      "offset_cm": [0.8, 0.0],
                      "size_cm": [thick_cm, length_cm],
                      "cpt": "geo", "label": "value"}],
    }


def fires(pf, rule, length_cm=5.6, thick_cm=0.30):
    report = pf.run(plan_with_bar(length_cm, thick_cm))
    return any(item["rule"] == rule for item in report.items)


def quiet_interval(pf, rule, values, **fixed):
    ok = [v for v in values if not fires(pf, rule, **{**fixed, **{fv_name(rule): v}})]
    if not ok:
        return None
    return min(ok), max(ok)


def fv_name(rule):
    return "length_cm" if rule == "R1" else "thick_cm"


def stated(pf, rule):
    """Interval declared in the preflight docstring for R1/R2."""
    text = pf.__doc__ or ""
    line = next((ln for ln in text.splitlines() if ln.strip().startswith(rule)), "")
    nums = [float(x) for x in re.findall(r"\d+\.\d+", line)]
    if len(nums) < 2:
        return None
    return nums[0], nums[1]


def guide_text():
    return GUIDE.read_text()


def guide_colorbar_interval():
    text = guide_text()
    m = re.search(r"色标长度\s*=\s*图框对应维度\s*×\s*([\d.]+)\s*~\s*([\d.]+)", text)
    t = re.search(r"色标厚度\s*=\s*([\d.]+)\s*~\s*([\d.]+)\s*cm", text)
    if not (m and t):
        return None, None
    return (float(m.group(1)), float(m.group(2))), (float(t.group(1)), float(t.group(2)))


def close(a, b, tol=1e-9):
    return abs(a - b) <= tol


def main():
    if not GUIDE.exists():
        print(f"missing guide: {GUIDE}")
        return 1
    pf = load_preflight()
    errors = []

    # R1 = length / frame height (frame is 10 x 8, vertical bar on MR).
    ratios = [i / 100 for i in range(50, 91)]
    r1_behaviour = quiet_interval(pf, "R1", [r * 8.0 for r in ratios])
    # R2 = thickness.
    thicks = [i / 100 for i in range(15, 56)]
    r2_behaviour = quiet_interval(pf, "R2", thicks, length_cm=5.6)
    if r1_behaviour is None or r2_behaviour is None:
        print("FAIL could not derive colourbar intervals from preflight")
        return 1
    r1_behaviour = (round(r1_behaviour[0] / 8.0, 2), round(r1_behaviour[1] / 8.0, 2))
    r2_behaviour = (round(r2_behaviour[0], 2), round(r2_behaviour[1], 2))

    checks = [
        ("R1 docstring", stated(pf, "R1"), r1_behaviour),
        ("R2 docstring", stated(pf, "R2"), r2_behaviour),
    ]
    g_len, g_thick = guide_colorbar_interval()
    checks.append(("layout-guide length", g_len, r1_behaviour))
    checks.append(("layout-guide thickness", g_thick, r2_behaviour))

    for name, declared, actual in checks:
        if declared is None:
            errors.append(f"{name}: interval not found")
            continue
        if not (close(declared[0], actual[0]) and close(declared[1], actual[1])):
            errors.append(f"{name}: {declared[0]:g}-{declared[1]:g} "
                          f"!= checker {actual[0]:g}-{actual[1]:g}")

    text = guide_text()
    stale = [s for s in ("0.65 ~ 0.85", "0.2 ~ 0.4 cm", "下限：不低于") if s in text]
    if stale:
        errors.append(f"layout-guide still has stale text: {stale}")
    if not ("shared" in text and "总版面" in text):
        errors.append("layout-guide does not document the multi-panel denominator")

    for err in errors:
        print(f"FAIL {err}")
    print(f"docs: {'PASS' if not errors else 'FAIL'} "
          f"(R1 {r1_behaviour[0]:g}-{r1_behaviour[1]:g}, "
          f"R2 {r2_behaviour[0]:g}-{r2_behaviour[1]:g}; guide matches behaviour)")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())