#!/usr/bin/env python3
"""Render this case through the real pipeline script (no copy, no divergence)."""
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
SKILLS = HERE.parents[1] / ".claude" / "skills"

sys.exit(subprocess.call([
    sys.executable,
    str(SKILLS / "gmt_plot-plot" / "scripts" / "render_figure.py"),
    str(HERE / "plan.json"),
    "--outdir", str(HERE / "build"),
]))