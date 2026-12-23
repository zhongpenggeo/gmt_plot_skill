#!/usr/bin/env python3
"""Check the rendered case against plan.json.

    python check.py              # PASS expected
    python check.py --self-test  # also prove the check can fail

Covers G3 (colorbar bbox), G4 (embellishment anchor corner) and G5 (size).
The self-test shifts the *plan's* legend offset by 0.5 cm; the render does not
move, so G4 must report the 0.5 cm divergence.
"""
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
SKILLS = HERE.parents[1] / ".claude" / "skills"
MEASURE = SKILLS / "gmt_plot-verify" / "scripts" / "measure.py"
BUILD = HERE / "build"
MANIFEST = BUILD / "manifest.json"


def measure(plan_path, out_name):
    return subprocess.call([
        sys.executable, str(MEASURE),
        "--manifest", str(MANIFEST),
        "--plan", str(plan_path),
        "--out", str(BUILD / out_name),
    ])


def main():
    if not MANIFEST.exists():
        print("missing build/manifest.json -- run render.py first")
        return 1

    code = measure(HERE / "plan.json", "defects.json")
    if code != 0:
        return code

    if "--self-test" in sys.argv:
        plan = json.loads((HERE / "plan.json").read_text())
        for el in plan["elements"]:
            if el["id"] == "legend_events":
                dx, dy = el.get("offset_cm", [0.0, 0.0])
                el["offset_cm"] = [dx, dy - 0.5]
        mutated = BUILD / "plan_mutated.json"
        mutated.write_text(json.dumps(plan, ensure_ascii=False, indent=2))
        if measure(mutated, "defects_mutated.json") == 0:
            print("SELF-TEST FAILED: mutated plan still passed")
            return 1
        rules = {x["rule"] for x in
                 json.loads((BUILD / "defects_mutated.json").read_text())["defects"]}
        if "G4" not in rules:
            print(f"SELF-TEST FAILED: expected a G4 defect, got {sorted(rules)}")
            return 1
        print("self-test ok: legend offset mutation rejected by G4")
    return 0


if __name__ == "__main__":
    sys.exit(main())
