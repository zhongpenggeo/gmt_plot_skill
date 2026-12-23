#!/usr/bin/env python3
"""Starting point when plan.json cannot express the figure.

Copy it next to the build directory and edit the drawing block:

    cp ${CLAUDE_SKILL_DIR}/references/handwritten_skeleton.py build/gmt_plot_hand.py
    python build/gmt_plot_hand.py

It keeps the contract that makes the rest of the pipeline work:

    steps/NN_<id>.pdf   cumulative snapshot after every logical layer
    manifest.json       {plan, final, page_cm, steps:[{index,id,kind,file}]}
    out.pdf             saved with crop=False, so page coordinates stay absolute

measure.py accepts a manifest whose "plan" is null: it then runs the checks
that do not need plan geometry (G1 page, T1 font size, T2 overlap).  For the
full G2-G5 checks, keep a plan.json that describes this figure.

Do not write a separate savefig path for the final PDF: the last snap() plus
the final savefig below is what measure.py expects.
"""
import json
import pathlib

import pygmt

OUT = pathlib.Path(__file__).resolve().parent
STEPS = OUT / "steps"
STEPS.mkdir(parents=True, exist_ok=True)
PLAN = OUT.parent / "plan.json"          # optional; may not exist

MARGIN = 1.5
PAGE_W, PAGE_H = 13.0, 7.0               # content + 2*margin, cm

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
fig.basemap(region=[0, 10, 0, 1], projection="X10c/4c",
            frame=["af", "WSne"])
snap(1, "frame", "frame")

fig.text(x=5, y=0.5, text="replace this with your figure",
         font="9p,Helvetica,black", justify="CM")
snap(2, "note", "text")

# ---------------------------------------------------------------- output
fig.savefig(OUT / "out.pdf", crop=False)
(OUT / "manifest.json").write_text(json.dumps({
    "plan": str(PLAN.resolve()) if PLAN.exists() else None,
    "final": str(OUT / "out.pdf"),
    "page_cm": [PAGE_W, PAGE_H],
    "steps": manifest,
}, ensure_ascii=False, indent=2))
print("rendered", len(manifest), "steps ->", OUT / "out.pdf")