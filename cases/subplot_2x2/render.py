#!/usr/bin/env python3
"""Render cases/subplot_2x2/plan.json to build/out.pdf.

crop=False + PS_MEDIA keep page coordinates absolute, which check.py relies on.

    python render.py             # correct frame spec from plan.json
    python render.py --broken    # reproduce the silent-empty-panel trap; check.py must FAIL
"""
import argparse
import json
import pathlib

import pygmt

HERE = pathlib.Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--broken", action="store_true",
                    help="use frame='lrtb' to reproduce the empty-panel trap")
    ap.add_argument("--out", default="build/out.pdf")
    args = ap.parse_args()

    plan = json.loads((HERE / "plan.json").read_text())
    pygmt.config(PS_MEDIA=plan["canvas"]["media"])

    sp = plan["subplot"]
    fig = pygmt.Figure()
    out = HERE / args.out
    out.parent.mkdir(parents=True, exist_ok=True)

    with fig.subplot(
        nrows=sp["nrows"],
        ncols=sp["ncols"],
        figsize=tuple(f"{v}c" for v in sp["figsize_cm"]),
        frame="lrtb" if args.broken else sp["frame"],
    ):
        for i, panel in enumerate(plan["panels"]):
            with fig.set_panel(panel=i):
                fig.basemap(
                    region=panel["region"],
                    projection="X?",
                    frame="af" if args.broken else ["af", "WSne"],
                )

    for el in plan["elements"]:
        if el["type"] == "colorbar":
            fig.colorbar(cmap="geo", position=el["position"], frame=el["frame"])

    fig.savefig(out, crop=False)
    print(f"rendered {out} (broken={args.broken})")


if __name__ == "__main__":
    main()