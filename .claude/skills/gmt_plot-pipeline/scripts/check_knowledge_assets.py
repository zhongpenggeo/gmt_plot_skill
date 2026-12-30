#!/usr/bin/env python3
"""Run the five knowledge-asset validators as one maintenance gate."""
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
SKILLS_ROOT = HERE.parents[1]


def main():
    checks = [
        (SKILLS_ROOT / "gmt_plot-plot/scripts/check_format_contracts.py",),
        (SKILLS_ROOT / "gmt_plot-plan/scripts/case_search.py", "--validate"),
        (SKILLS_ROOT / "gmt_plot-plan/scripts/cpt_lookup.py", "--self-test"),
        (SKILLS_ROOT / "gmt_plot-pipeline/scripts/error_lookup.py", "--validate", "--self-test"),
        (SKILLS_ROOT / "gmt_plot-pipeline/scripts/api_probe.py", "--validate-snapshots"),
    ]
    for command in checks:
        result = subprocess.run([sys.executable, *map(str, command)], check=False)
        if result.returncode != 0:
            return result.returncode
    print("PASS knowledge assets: formats, cases, CPT, errors, api snapshots")
    return 0


if __name__ == "__main__":
    sys.exit(main())
