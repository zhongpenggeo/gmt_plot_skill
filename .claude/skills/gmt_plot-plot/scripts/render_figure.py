#!/usr/bin/env python3
"""Render plan.json with PyGMT, saving one snapshot per element.

Each module call is followed by savefig(steps/NN_<id>.pdf, crop=False), so the
k-th snapshot minus the (k-1)-th tells us exactly what the k-th call drew.
That is the element-identity mechanism: no tags, no subset re-rendering, no
image recognition.

    python render_figure.py plan.json [--outdir build] [--final out.pdf]

Writes:
    build/steps/01_frame.pdf ...      cumulative snapshots
    build/manifest.json               id/kind/file per step
    build/out.pdf                     final figure (uncropped)
"""
import argparse
import json
import pathlib
import sys

import pygmt

SKIP_TYPES = {"legend", "scalebar", "northarrow", "inset"}


def _g(v):
    return f"{0.0 if abs(v) < 1e-9 else v:g}"


def colorbar_position(el):
    """Derive a GMT -D string from anchor / offset_cm / size_cm.

    Three GMT behaviours are counter-intuitive and were verified empirically
    (GMT 6.7): +o is positive **inward**, so the plan's right/up convention is
    negated here; +w is <length>/<thickness>; the bar is vertical unless +h.
    Never hand-write the position string -- let this function build it.
    """
    anchor = el["anchor"].upper()
    if anchor[1] not in "LR":
        raise ValueError(f"colorbar anchor must be on a L/R side, got {anchor}")
    dx, dy = (el.get("offset_cm") or [0.0, 0.0])[:2]
    w, h = el["size_cm"]
    vertical = anchor[1] in "LR"
    length, thick = (h, w) if vertical else (w, h)
    pos = f"j{anchor}+o{_g(-dx)}c/{_g(-dy)}c+w{_g(length)}c/{_g(thick)}c"
    return pos if vertical else pos + "+h"


def draw_layer(fig, layer):
    kind = layer["type"]
    common = {}
    if "region" in layer:
        common["region"] = layer["region"]
    if "projection" in layer:
        common["projection"] = layer["projection"]
    if kind == "grdimage":
        fig.grdimage(grid=layer["grid"], cmap=layer.get("cmap", "geo"),
                     shading=layer.get("shading"), **common)
    elif kind == "coast":
        fig.coast(shorelines=layer.get("shorelines"),
                  water=layer.get("water"), land=layer.get("land"),
                  borders=layer.get("borders"), **common)
    elif kind == "plot":
        fig.plot(data=layer["data"], style=layer.get("style", "c0.2c"),
                 fill=layer.get("fill"), pen=layer.get("pen"), **common)
    elif kind == "text":
        fig.text(x=layer["x"], y=layer["y"], text=layer["text"],
                 font=layer.get("font", "8p,Helvetica,black"),
                 justify=layer.get("justify", "CM"), **common)
    elif kind == "frame":
        fig.basemap(frame=layer.get("frame", ["af", "WSne"]), **common)
    else:
        raise ValueError(f"unsupported layer type: {kind}")


def draw_element(fig, el, region, projection):
    kind = el["type"]
    if kind == "colorbar":
        fig.colorbar(cmap=el.get("cpt", "geo"), position=colorbar_position(el),
                     frame=el.get("frame", "af"))
    elif kind == "text":
        fig.text(x=el["x"], y=el["y"], text=el["text"],
                 font=el.get("font", "8p,Helvetica,black"),
                 justify=el.get("justify", "CM"),
                 region=region, projection=projection)
    else:
        raise ValueError(f"unsupported element type: {kind}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--outdir", default="build")
    ap.add_argument("--final", default="out.pdf")
    args = ap.parse_args()

    plan = json.loads(pathlib.Path(args.plan).read_text())
    outdir = pathlib.Path(args.outdir)
    steps = outdir / "steps"
    steps.mkdir(parents=True, exist_ok=True)

    base = plan["figure"].get("base_font_pt", 8)
    title = plan["figure"].get("title_pt", round(base * 1.25, 1))
    panel = plan["figure"].get("panel_label_pt", round(base * 1.3, 1))
    pygmt.config(
        PS_MEDIA=plan["figure"].get("media", "A4"),
        FONT_ANNOT_PRIMARY=f"{base}p,Helvetica,black",
        FONT_LABEL=f"{base}p,Helvetica,black",
        FONT_TITLE=f"{title}p,Helvetica-Bold,black",
        FONT_HEADING=f"{panel}p,Helvetica-Bold,black",
    )

    fig = pygmt.Figure()
    manifest = []

    def snapshot(idx, sid, kind):
        name = f"{idx:02d}_{sid}.pdf"
        fig.savefig(steps / name, crop=False)
        manifest.append({"index": idx, "id": sid, "kind": kind, "file": name})

    region = plan["map"]["region"]
    projection = plan["map"]["projection"]

    idx = 0
    for layer in plan.get("layers", []):
        layer.setdefault("region", region)
        layer.setdefault("projection", projection)
        draw_layer(fig, layer)
        idx += 1
        snapshot(idx, layer.get("id", layer["type"]), layer["type"])

    # frame last among structure so annotations sit on top of the data
    draw_layer(fig, {"type": "frame", "region": region,
                     "projection": projection,
                     "frame": plan["map"].get("frame", ["af", "WSne"])})
    idx += 1
    snapshot(idx, "frame", "frame")

    for el in plan.get("elements", []):
        if not el.get("on", True):
            continue
        if el["type"] in SKIP_TYPES:
            print(f"  skip {el['id']}: {el['type']} renderer not implemented yet",
                  file=sys.stderr)
            continue
        draw_element(fig, el, region, projection)
        idx += 1
        snapshot(idx, el["id"], el["type"])

    final = outdir / args.final
    fig.savefig(final, crop=False)

    (outdir / "manifest.json").write_text(json.dumps(
        {"plan": str(args.plan), "final": str(final), "steps": manifest},
        ensure_ascii=False, indent=2))
    print(f"rendered {len(manifest)} steps -> {final}")


if __name__ == "__main__":
    main()