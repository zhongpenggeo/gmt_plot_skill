#!/usr/bin/env python3
"""Check the rendered case against plan.json.

    python check.py              # PASS expected
    python check.py --self-test  # also prove the checks can fail

The case must be able to fail; --self-test runs two mutations and requires:
  * colorbar offset shifted by 0.4 cm in the plan  -> G3 defect
  * annotation moved onto the busy coastline       -> D1 warning
The second one needs a re-render, because it moves ink, not just the plan.
"""
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
SKILLS = HERE.parents[1] / ".claude" / "skills"
MEASURE = SKILLS / "gmt_plot-verify" / "scripts" / "measure.py"
RENDER = SKILLS / "gmt_plot-plot" / "scripts" / "render_figure.py"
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

        # D1: move the annotation onto the Fujian coastline and re-render
        plan = json.loads((HERE / "plan.json").read_text())
        for el in plan["elements"]:
            if el["type"] == "text":
                el["x"], el["y"] = 113.0, 22.0
        dense = BUILD / "dense"
        dense_plan = BUILD / "plan_dense.json"
        dense_plan.write_text(json.dumps(plan, ensure_ascii=False, indent=2))
        subprocess.check_call([sys.executable, str(RENDER), str(dense_plan),
                               "--outdir", str(dense)], stdout=subprocess.DEVNULL)
        subprocess.call([sys.executable, str(MEASURE),
                         "--manifest", str(dense / "manifest.json"),
                         "--plan", str(dense_plan),
                         "--out", str(dense / "defects.json")])
        found = {x["rule"] for x in
                 json.loads((dense / "defects.json").read_text())["defects"]}
        if "D1" not in found:
            print(f"SELF-TEST FAILED: expected D1, got {sorted(found)}")
            return 1
        print("self-test ok: label over dense data flagged by D1")
    return 0


if __name__ == "__main__":
    sys.exit(main())