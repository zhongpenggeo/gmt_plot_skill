#!/usr/bin/env python3
"""Check the rendered case against plan.json.

    python check.py              # PASS expected
    python check.py --self-test  # also prove the check can fail (mutated plan)

The case must be able to fail; --self-test asserts that by shifting the
colorbar offset in a copy of the plan and requiring a G3 defect.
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
            if el.get("type") == "colorbar":
                dx, dy = el.get("offset_cm", [0.0, 0.0])
                el["offset_cm"] = [dx + 0.4, dy]
        mutated = BUILD / "plan_mutated.json"
        mutated.write_text(json.dumps(plan, ensure_ascii=False, indent=2))
        if measure(mutated, "defects_mutated.json") == 0:
            print("SELF-TEST FAILED: mutated plan still passed")
            return 1
        print("self-test ok: mutated plan rejected")
    return 0


if __name__ == "__main__":
    sys.exit(main())