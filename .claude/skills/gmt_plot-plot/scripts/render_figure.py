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
import io
import json
import pathlib
import sys

import pygmt
from pygmt.params import Position

SKIP_TYPES = set()
# declared for preflight (R12 symbol size / coverage) -- the markers themselves
# come from a `plot` layer, there is nothing to place here.
PLAN_ONLY = {"symbol"}


def _g(v):
    return f"{0.0 if abs(v) < 1e-9 else v:g}"


def _cm(v):
    """Plan lengths are plain numbers in cm; GMT wants a unit suffix."""
    return f"{_g(v)}c"


def plot_position(el, fw, fh):
    """Place an embellishment at an explicit point of the frame (cm, y up).

    The plan's coordinate convention is Cartesian: the anchor code names the
    corner of the *element* that goes to `frame corner + offset_cm`, with
    offset positive right/up.  GMT's own +o offset is not Cartesian (positive
    is inward, see ``colorbar_position``), so instead of translating signs we
    bypass +o entirely and hand GMT the absolute point through
    ``cstype="plotcoords"``.  Verified to reproduce the plan bbox to 0.00 cm
    for legend, inset and scalebar.
    """
    anchor = el["anchor"].upper()
    dx, dy = (el.get("offset_cm") or [0.0, 0.0])[:2]
    fx = {"L": 0.0, "C": 0.5, "R": 1.0}[anchor[1]]
    fy = {"B": 0.0, "M": 0.5, "T": 1.0}[anchor[0]]
    return Position(refpoint=(fx * fw + dx, fy * fh + dy),
                    cstype="plotcoords", anchor=anchor)


def legend_spec(el):
    """plan items -> GMT legend spec text (modern format).

    ``S [<dx1>] <symbol> <size> <fill> <pen> [<dx2>] <text>``
    """
    gap1 = el.get("symbol_gap_cm", 0.15)
    gap2 = el.get("text_gap_cm", 0.2)
    lines = []
    for it in el["items"]:
        sym = it.get("symbol", "c")
        size = _cm(it.get("size_cm", 0.25))
        fill = it.get("fill", "black")
        pen = it.get("pen", "0.5p")
        lines.append(f"S {_cm(gap1)} {sym} {size} {fill} {pen} {_cm(gap2)} {it['text']}")
    return "\n".join(lines) + "\n"


def element_bbox(el, fw, fh):
    """Plan anchor/offset/size -> (x0, y0, x1, y1) in frame cm, y up.

    Must stay identical to preflight.element_bbox and measure.expected_bbox:
    the anchor code names the corner of the *element* that lands on
    frame-corner + offset_cm.
    """
    anchor = el["anchor"].upper()
    dx, dy = (el.get("offset_cm") or [0.0, 0.0])[:2]
    w, h = el["size_cm"]
    fx = {"L": 0.0, "C": 0.5, "R": 1.0}[anchor[1]]
    fy = {"B": 0.0, "M": 0.5, "T": 1.0}[anchor[0]]
    ax = fx * fw + dx
    ay = fy * fh + dy
    return (ax - fx * w, ay - fy * h, ax - fx * w + w, ay - fy * h + h)


def colorbar_position(el, fw, fh):
    """Derive a GMT -D string from the plan bbox.

    Verified counter-intuitive GMT 6.7 behaviours (each cost an experiment):
      * ``-Dj``/``-DJ`` + ``+o`` do NOT mean "the bar's corner sits at
        frame+offset"; only ``-Dx`` with ``+jBL`` does, and it reproduces the
        plan bbox to 0.00 cm for every corner.
      * with the plan's fonts and ``-H`` the default side is fixed:
        annotations+label sit to the *right* of a vertical bar and *below* a
        horizontal one.  A bar on the left (vertical) or on top (horizontal)
        therefore gets its labels on the map side and needs ``+mal``.
        ``+ma+ml`` does not parse -- only ``+ma`` takes effect.
      * that default side also drifts with GMT's font auto-scaling, so this
        rule only holds together with ``H=True`` below.
      * ``+w`` is ``<length>/<thickness>``; ``+h`` selects horizontal.
    """
    x0, y0, x1, y1 = element_bbox(el, fw, fh)
    w, h = el["size_cm"]
    vertical = h >= w
    length, thick = (h, w) if vertical else (w, h)
    pos = f"x{_g(x0)}c/{_g(y0)}c+jBL+w{_g(length)}c/{_g(thick)}c"
    if not vertical:
        pos += "+h"
        if (y0 + y1) / 2 > fh / 2:   # bar above the frame: labels would fall inside
            pos += "+mal"
    elif (x0 + x1) / 2 < fw / 2:     # bar on the left: labels would fall inside
        pos += "+mal"
    return pos


def resolve_cpt(spec, cache_dir, key):
    """str -> built-in name or path; dict -> makecpt into build/cpt/<key>.cpt.

    Plans need a CPT with a real data range (depth 0-700 km, magnitude 5-8);
    a bare built-in name would annotate 0-1 or the CPT's own default range.
    """
    if not isinstance(spec, dict):
        return spec
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{key}.cpt"
    pygmt.makecpt(cmap=spec.get("base", "geo"), series=spec["range"],
                  continuous=spec.get("continuous", True),
                  reverse=spec.get("reverse", False), output=str(path))
    return str(path)


def normalize_frame(frame):
    """plan frame list -> what PyGMT actually accepts.

    PyGMT maps a *list* of frame items to separate -B calls; a standalone
    "+t<title>" item then arrives without an axes prefix and GMT rejects the
    whole -B ("Offending option -BWSne").  The title/subtitle modifiers belong
    to one -B invocation, so merge every "+..." item into the last axis item:
    ["af", "WSne", "+tT"] -> ["af", "WSne+tT"].  Verified against PyGMT 0.19.
    """
    if isinstance(frame, str):
        return frame
    frame = list(frame)
    mods = [f for f in frame if f.startswith("+")]
    axes = [f for f in frame if not f.startswith("+")]
    if mods:
        if axes:
            axes[-1] = axes[-1] + "".join(mods)
        else:
            axes = ["".join(mods)]
    return axes


def draw_layer(fig, layer, cpt_dir):
    kind = layer["type"]
    common = {}
    if "region" in layer:
        common["region"] = layer["region"]
    if "projection" in layer:
        common["projection"] = layer["projection"]
    if kind == "grdimage":
        fig.grdimage(grid=layer["grid"],
                     cmap=resolve_cpt(layer.get("cmap", "geo"), cpt_dir, layer.get("id", "grid")),
                     shading=layer.get("shading"), **common)
    elif kind == "coast":
        fig.coast(shorelines=layer.get("shorelines"),
                  water=layer.get("water"), land=layer.get("land"),
                  borders=layer.get("borders"), **common)
    elif kind == "plot":
        # no style == a line; passing style="" sends an empty -S and GMT draws
        # nothing at all (silently -- the axis frame still comes out fine).
        kw = {}
        if layer.get("style"):
            kw["style"] = layer["style"]
        fig.plot(data=layer["data"], fill=layer.get("fill"),
                 pen=layer.get("pen"), **kw, **common)
    elif kind == "text":
        fig.text(x=layer["x"], y=layer["y"], text=layer["text"],
                 font=layer.get("font", "8p,Helvetica,black"),
                 justify=layer.get("justify", "CM"), **common)
    elif kind == "frame":
        fig.basemap(frame=normalize_frame(layer.get("frame", ["af", "WSne"])),
                    **common)
    else:
        raise ValueError(f"unsupported layer type: {kind}")


def draw_element(fig, el, region, projection, fw, fh, cpt_dir):
    kind = el["type"]
    if kind == "colorbar":
        fig.colorbar(cmap=resolve_cpt(el.get("cpt", "geo"), cpt_dir, el["id"]),
                     position=colorbar_position(el, fw, fh),
                     frame=el.get("frame", "af"),
                     # GMT >= 6.5 auto-scales colorbar fonts by bar length (a
                     # 5 cm bar lands at 4 pt); -H keeps the plan's typography.
                     H=True)
    elif kind == "text":
        fig.text(x=el["x"], y=el["y"], text=el["text"],
                 font=el.get("font", "8p,Helvetica,black"),
                 justify=el.get("justify", "CM"),
                 region=region, projection=projection)
    elif kind == "legend":
        w = el["size_cm"][0]
        fig.legend(spec=io.StringIO(legend_spec(el)),
                   position=plot_position(el, fw, fh),
                   width=_cm(w), box=el.get("box", True))
    elif kind == "scalebar":
        length = el.get("length", f"{_g(el['length_km'])}k")
        fig.scalebar(length=length, position=plot_position(el, fw, fh),
                     fancy=el.get("fancy", True), box=el.get("box", True),
                     label=el.get("label", False))
    elif kind == "northarrow":
        fig.directional_rose(position=plot_position(el, fw, fh),
                             width=_cm(el["size_cm"][0]),
                             fancy=el.get("fancy", 1),
                             labels=el.get("labels", False))
    elif kind == "inset":
        w, h = el["size_cm"]
        with fig.inset(position=plot_position(el, fw, fh), width=_cm(w),
                       height=_cm(h), box=el.get("box", True)):
            for layer in el.get("layers", []):
                layer.setdefault("region", el["region"])
                layer.setdefault("projection", el["projection"])
                draw_layer(fig, layer, cpt_dir)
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
    cpt_dir = outdir / "cpt"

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
    fw, fh = plan["map"]["frame_cm"]

    idx = 0
    for layer in plan.get("layers", []):
        layer.setdefault("region", region)
        layer.setdefault("projection", projection)
        draw_layer(fig, layer, cpt_dir)
        idx += 1
        snapshot(idx, layer.get("id", layer["type"]), layer["type"])

    # frame last among structure so annotations sit on top of the data
    draw_layer(fig, {"type": "frame", "region": region,
                     "projection": projection,
                     "frame": plan["map"].get("frame", ["af", "WSne"])},
               cpt_dir)
    idx += 1
    snapshot(idx, "frame", "frame")

    for el in plan.get("elements", []):
        if not el.get("on", True):
            continue
        if el["type"] in PLAN_ONLY:
            continue
        if el["type"] in SKIP_TYPES:
            print(f"  skip {el['id']}: {el['type']} renderer not implemented yet",
                  file=sys.stderr)
            continue
        draw_element(fig, el, region, projection, fw, fh, cpt_dir)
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