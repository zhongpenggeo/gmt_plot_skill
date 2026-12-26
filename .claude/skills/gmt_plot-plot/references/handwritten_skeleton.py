#!/usr/bin/env python3
"""Starting point when plan.json cannot express the figure.

Copy it into the build directory as the canonical deliverable and edit the
drawing block:

    cp ${CLAUDE_SKILL_DIR}/references/handwritten_skeleton.py build/plot.py
    python build/plot.py

Prototypes belong under build/proto/ (e.g. build/proto/try_colors.py) so the
deliverable name stays stable; finalize.py looks for build/plot.py first.
The script chdirs to the workspace root, so data paths are short and
relative (this also avoids GMT's long-absolute-input-path crash with -I).

A plan.json is still required by the workflow, even on this route.  It is the
minimal, hand-authored plan with render_mode="handwritten" (or "template"):

    {
      "render_mode": "handwritten",
      "route": {
        "pattern": "panels_template",
        "reference": "gmt_plot-plot/references/handwritten_skeleton.py",
        "fallbacks": [{
          "kind": "handwritten", "target": "figure",
          "reason": "one-off composition", "missing_capability": "structured fields",
          "reference": "gmt_plot-plot/references/handwritten_skeleton.py",
          "requires_visual": ["A1"]
        }]
      },
      "figure": {"page_cm": [13.0, 7.0]},
      "map":    {"frame_cm": [10.0, 4.0]},
      "layout": {"panels": {"rows": 1, "cols": 1, "gap_cm": 0}},
      "acceptance": [{"id": "A1", "text": "main frame is 10x4 cm",
                      "check": {"type": "visual"}}]
    }

Select the route first with gmt_plot-plan/scripts/route.py --list/--show.
preflight.py checks that plan, measure.py uses its frame_cm for G2-G5, and
finalize.py refuses to deliver without it.  Close with
`closeout.py --workdir .` (it runs finalize `--ensure`).

This script is the deliverable, though: it must still run when plan.json is
gone.  Copy the plan's page_cm / frame_cm / font size into the CONFIG block
below by hand; never read plan.json at runtime.  `finalize.py --rerun` copies
the workspace to a scratch directory, deletes the plan chain and reruns this
script, so a runtime read would fail delivery.  manifest.json still records
the plan path as provenance (a string, not a read).

It keeps the contract that makes the rest of the pipeline work:

    steps/NN_<id>.pdf   cumulative measurement checkpoints (compact policy)
    manifest.json       {plan, final, page_cm, steps_mode, steps:[...]}
    out.pdf             saved with crop=False, so page coordinates stay absolute

Compact policy: keep one final data/frame checkpoint and snapshot each element
whose geometry or text placement must be attributed.  Do not snapshot every
row, shell command or text call; cumulative PDF exports are the main cost on
raster-heavy maps.  Step PDFs are measurement artifacts, not the visual review
path (that is preview/lowres/final.png).

Do not write a separate savefig path for the final PDF: the final snap() plus
the savefig below is what measure.py expects.
"""
import json
import os
import pathlib

import pygmt

OUT = pathlib.Path(__file__).resolve().parent
# build/plot.py -> workspace; build/proto/<name>.py -> workspace; elsewhere
# the script's own directory is the workspace.  Keep this block when copying a
# prototype back to build/plot.py: the same source must work in both places.
if OUT.name == "build":
    ROOT = OUT.parent
elif OUT.name == "proto" and OUT.parent.name == "build":
    ROOT = OUT.parent.parent
else:
    ROOT = OUT
os.chdir(ROOT)                           # data paths below are relative to it
STEPS = OUT / "steps"
STEPS.mkdir(parents=True, exist_ok=True)
for _stale in STEPS.glob("*.pdf"):
    _stale.unlink()                      # no full-mode leftovers after compact
PLAN = ROOT / "plan.json"                # recorded in manifest; never read

# ============================== CONFIG ==================================
# Keep these in sync with plan.json by hand.  The script does not read the
# plan at runtime: it must survive a clean-copy rerun with plan.json removed.
# Data paths you add below are relative to ROOT (the workspace root).
MARGIN = 1.5                             # page margin on every side (cm)
PAGE_W, PAGE_H = 13.0, 7.0               # = plan.figure.page_cm
FRAME_W, FRAME_H = 10.0, 4.0             # = plan.map.frame_cm
BASE_FONT_PT = 8.0                       # = plan.figure.base_font_pt
# ========================================================================

fig = pygmt.Figure()
pygmt.config(
    PS_MEDIA=f"{PAGE_W:g}cx{PAGE_H:g}c",
    MAP_FRAME_TYPE="plain",              # GMT 6.7 defaults to fancy
    FONT_ANNOT_PRIMARY=f"{BASE_FONT_PT:g}p,Helvetica,black",
    FONT_LABEL=f"{BASE_FONT_PT:g}p,Helvetica,black",
)
# GMT/PyGMT puts the first plot one inch inside the page. Reset to the true
# lower-left corner, then move to MARGIN; both are absolute page coordinates.
fig.shift_origin(xshift="0c", yshift="0c")
fig.shift_origin(xshift=f"{MARGIN:g}c", yshift=f"{MARGIN:g}c")

manifest = []


def snap(idx, sid, kind):
    """Cumulative measurement checkpoint: step k minus k-1 is step k's ink."""
    name = f"{idx:02d}_{sid}.pdf"
    fig.savefig(STEPS / name, crop=False)
    manifest.append({"index": idx, "id": sid, "kind": kind, "file": name})


# ---------------------------------------------------------------- drawing
# Replace everything below.  The frame checkpoint is always kept; add snap()
# after a plan element only when that element needs its own measurement record.
fig.basemap(region=[0, 10, 0, 1],
            projection=f"X{FRAME_W:g}c/{FRAME_H:g}c",
            frame=["af", "WSne"])
snap(1, "frame", "frame")

fig.text(x=5, y=0.5, text="replace this with your figure",
         font="9p,Helvetica,black", justify="CM")
# No snapshot for this ordinary annotation: final-PDF T2/T4 still see it, and
# the frame checkpoint already records the data/ink state used by D1.

# ---------------------------------------------------------------- output
fig.savefig(OUT / "out.pdf", crop=False)
(OUT / "manifest.json").write_text(json.dumps({
    "plan": str(PLAN.resolve()),
    "final": str(OUT / "out.pdf"),
    "page_cm": [PAGE_W, PAGE_H],
    "steps_mode": "compact",
    "steps": manifest,
}, ensure_ascii=False, indent=2))
print("rendered", len(manifest), "steps ->", OUT / "out.pdf")
