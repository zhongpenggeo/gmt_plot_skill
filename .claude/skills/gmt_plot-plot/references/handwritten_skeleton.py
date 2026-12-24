#!/usr/bin/env python3
"""Starting point when plan.json cannot express the figure.

Copy it next to the build directory and edit the drawing block:

    cp ${CLAUDE_SKILL_DIR}/references/handwritten_skeleton.py build/gmt_plot_hand.py
    python build/gmt_plot_hand.py

A plan.json is still required, even on this route.  It is the minimal,
hand-authored plan with render_mode="handwritten" (or "template"):

    {
      "render_mode": "handwritten",
      "figure": {"page_cm": [13.0, 7.0]},
      "map":    {"frame_cm": [10.0, 4.0]},
      "layout": {"panels": {"rows": 1, "cols": 1, "gap_cm": 0}},
      "acceptance": [{"id": "A1", "text": "main frame is 10x4 cm",
                      "check": {"type": "visual"}}]
    }

preflight.py checks that plan, measure.py uses its frame_cm for G2-G5, and
finalize.py refuses to deliver without it.  If plan.json is missing this
script stops immediately instead of producing an unsupervised PDF.

It keeps the contract that makes the rest of the pipeline work:

    steps/NN_<id>.pdf   cumulative snapshot after every logical layer
    manifest.json       {plan, final, page_cm, steps:[{index,id,kind,file}]}
    out.pdf             saved with crop=False, so page coordinates stay absolute

Do not write a separate savefig path for the final PDF: the last snap() plus
the final savefig below is what measure.py expects.
"""
import json
import pathlib
import sys

import pygmt

OUT = pathlib.Path(__file__).resolve().parent
STEPS = OUT / "steps"
STEPS.mkdir(parents=True, exist_ok=True)
PLAN = OUT.parent / "plan.json"

if not PLAN.exists():
    sys.exit(
        f"{PLAN} is required: write the minimal handwritten plan described "
        "in this file's docstring, run preflight.py, then rerun this script."
    )
plan = json.loads(PLAN.read_text())
if plan.get("render_mode") not in (None, "handwritten", "template"):
    sys.exit(
        f"{PLAN}: render_mode is {plan.get('render_mode')!r}; a hand-written "
        "script needs 'handwritten' or 'template' (or omit the key)."
    )

MARGIN = 1.5
PAGE_W, PAGE_H = 13.0, 7.0               # content + 2*margin, cm
FRAME_W, FRAME_H = 10.0, 4.0             # plan.map.frame_cm

# Take geometry from the plan when it declares it, so the script and the
# measurement cannot drift apart.  Defaults above are only for the first run.
_page = (plan.get("figure") or {}).get("page_cm")
if _page:
    PAGE_W, PAGE_H = (float(v) for v in _page)
_frame = (plan.get("map") or {}).get("frame_cm")
if _frame:
    FRAME_W, FRAME_H = (float(v) for v in _frame)

fig = pygmt.Figure()
pygmt.config(
    PS_MEDIA=f"{PAGE_W:g}cx{PAGE_H:g}c",
    MAP_FRAME_TYPE="plain",              # GMT 6.7 defaults to fancy
    FONT_ANNOT_PRIMARY="8p,Helvetica,black",
    FONT_LABEL="8p,Helvetica,black",
)
# Zero GMT's default one-inch page margin; the frame then sits at MARGIN from
# a known absolute page corner.
fig.shift_origin(xshift=f"{MARGIN:g}c", yshift=f"{MARGIN:g}c")

manifest = []


def snap(idx, sid, kind):
    """Cumulative snapshot: step k minus k-1 is what step k drew."""
    name = f"{idx:02d}_{sid}.pdf"
    fig.savefig(STEPS / name, crop=False)
    manifest.append({"index": idx, "id": sid, "kind": kind, "file": name})


# ---------------------------------------------------------------- drawing
# Replace everything below.  One snap() after each logical layer keeps the
# per-module attribution that preview.py and measure.py rely on.
fig.basemap(region=[0, 10, 0, 1],
            projection=f"X{FRAME_W:g}c/{FRAME_H:g}c",
            frame=["af", "WSne"])
snap(1, "frame", "frame")

fig.text(x=5, y=0.5, text="replace this with your figure",
         font="9p,Helvetica,black", justify="CM")
snap(2, "note", "text")

# ---------------------------------------------------------------- output
fig.savefig(OUT / "out.pdf", crop=False)
(OUT / "manifest.json").write_text(json.dumps({
    "plan": str(PLAN.resolve()),
    "final": str(OUT / "out.pdf"),
    "page_cm": [PAGE_W, PAGE_H],
    "steps": manifest,
}, ensure_ascii=False, indent=2))
print("rendered", len(manifest), "steps ->", OUT / "out.pdf")