#!/usr/bin/env python3
"""Turn plan.json into a readable PyGMT script, then run that script.

The script is the artefact, not a side effect: generation is the only render
path, so what you read in build/gmt_plot.py is exactly what produced the PDF.
Users are expected to hand-edit it -- perfect plans are not the goal.  The
generated script is standalone (plain pygmt, absolute/derived paths) and
writes the same step snapshots + manifest that measure.py consumes.

    python render_figure.py plan.json [--outdir build] [--final out.pdf]
                                       [--script PATH] [--check] [--strict]
                                       [--no-preview]
    python render_figure.py --list-support

Writes:
    build/gmt_plot.py                 the script (executed by this command)
    build/steps/NN_<id>.pdf           cumulative snapshots, one per module
    build/preview/contact.png         all snapshots tiled; diff_NN_<id>.png
                                      shows only what module NN added
    build/manifest.json               id/kind/file per step
    build/out.pdf                     final figure (uncropped; auto page = content + margin)

Re-running overwrites build/gmt_plot.py.  Keep hand edits as a separate copy
(e.g. gmt_plot_hand.py) if you need both.

Unknown plan keys are reported (``--strict`` makes them fatal) instead of being
silently dropped.  A ``raw`` layer is emitted verbatim and snapshotted, but has
no geometry contract (preflight R17 WARN).
"""
import argparse
import json
import pathlib
import subprocess
import sys
import textwrap

PLAN_ONLY = set()

# Fields each branch consumes.  Anything outside type+common+these is silently
# ignored by the emitter, so main() lints plans against this table instead.
COMMON_LAYER_KEYS = {"id", "type", "region", "projection"}
LAYER_KEYS = {
    "grdimage": {"grid", "cmap", "shading"},
    "coast": {"shorelines", "water", "land", "borders",
              "area_thresh", "resolution"},
    "plot": {"data", "fill", "pen", "style"},
    "meca": {"event", "spec", "scale", "convention", "component",
             "compression_fill", "extension_fill", "pen", "outline", "nodal"},
    "histogram": {"data", "series", "histtype", "fill", "pen", "bar_width",
                  "bar_offset", "center", "horizontal", "cumulative",
                  "distribution", "stairs", "annotate", "frame"},
    "text": {"x", "y", "text", "font", "justify"},
    "frame": {"frame"},
    "raw": {"code", "note"},
}
COMMON_ELEMENT_KEYS = {"id", "type", "anchor", "offset_cm", "size_cm",
                       "on", "cells"}
ELEMENT_KEYS = {
    "colorbar": {"cpt", "label", "frame"},
    "legend": {"items", "box", "symbol_gap_cm", "text_gap_cm"},
    "scalebar": {"length", "length_km", "fancy", "box", "label"},
    "northarrow": {"fancy", "labels"},
    "inset": {"region", "projection", "layers", "box"},
    "text": {"x", "y", "text", "font", "justify", "dense_ok"},
}

# Raw layers execute plan-supplied source.  The plan is local and trusted, but
# keep the obvious footguns out: a raw block draws, it does not import, write
# files or call the interpreter.
RAW_FORBIDDEN = ("import ", "savefig", "open(", "eval(", "exec(",
                 "__", "os.", "sys.", "subprocess")


def lint_plan(plan):
    """Unknown/unsupported plan keys -> human-readable warnings."""
    out = []
    groups = (("layer", plan.get("layers", []),
               COMMON_LAYER_KEYS, LAYER_KEYS),
              ("element", plan.get("elements", []),
               COMMON_ELEMENT_KEYS, ELEMENT_KEYS))
    for noun, items, common, table in groups:
        for item in items:
            kind = item.get("type")
            if kind not in table:
                out.append(f"{noun} {item.get('id', '?')!r}: "
                           f"unsupported type {kind!r}")
                continue
            extra = sorted(set(item) - common - table[kind])
            for key in extra:
                out.append(f"{noun} {item.get('id', '?')!r} ({kind}): "
                           f"unknown key {key!r} -- ignored by the renderer")
    return out


def print_support():
    print("layers (type + common " + ", ".join(sorted(COMMON_LAYER_KEYS)) + "):")
    for kind, keys in sorted(LAYER_KEYS.items()):
        print(f"  {kind:12s} {', '.join(sorted(keys)) or '-'}")
    print("elements (type + common "
          + ", ".join(sorted(COMMON_ELEMENT_KEYS)) + "):")
    for kind, keys in sorted(ELEMENT_KEYS.items()):
        print(f"  {kind:12s} {', '.join(sorted(keys)) or '-'}")
    print("raw layer: 'code' is emitted verbatim and snapshotted, but not "
          "measured (preflight R17 WARN)")

# --- plan -> numbers -------------------------------------------------------

def _g(v):
    return f"{0.0 if abs(v) < 1e-9 else v:g}"


def _cm(v):
    return f"{_g(v)}c"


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


def anchor_xy(el, fw, fh):
    """Where the element's anchor corner should land (frame cm, y up)."""
    anchor = el["anchor"].upper()
    dx, dy = (el.get("offset_cm") or [0.0, 0.0])[:2]
    fx = {"L": 0.0, "C": 0.5, "R": 1.0}[anchor[1]]
    fy = {"B": 0.0, "M": 0.5, "T": 1.0}[anchor[0]]
    return fx * fw + dx, fy * fh + dy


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
        rule only holds together with ``H=True`` in the generated call.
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


def legend_spec(el):
    """Plan items -> GMT legend spec text (modern format).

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


# --- emitters --------------------------------------------------------------

def emit_cpt(spec, key, out, indent=""):
    """Return (lines, expression) for a CPT spec.

    str  -> use as-is (built-in name or path)
    dict -> emit pygmt.makecpt into CPT/<key>.cpt, so the annotations show the
            plan's real data range instead of the CPT's own default (0-1).
    """
    if not isinstance(spec, dict):
        return [], repr(spec)
    path_expr = f"str(CPT / {key + '.cpt'!r})"
    args = [f"cmap={spec.get('base', 'geo')!r}", f"series={spec['range']!r}",
            f"continuous={spec.get('continuous', True)!r}",
            f"reverse={spec.get('reverse', False)!r}",
            f"output={path_expr}"]
    return [f"{indent}pygmt.makecpt({', '.join(args)})"], path_expr


def _data_path(value, base):
    """Resolve plan-relative data paths so the script runs from any cwd."""
    if not isinstance(value, str) or value.startswith("@") or "://" in value:
        return value
    p = pathlib.Path(value)
    return str(p if p.is_absolute() else (base / p).resolve())


# --- page geometry ---------------------------------------------------------

# Page sizes in cm.  "auto" is not here: it is derived from the content.
MEDIA_CM = {"A4": (21.0, 29.7), "letter": (21.59, 27.94)}


COLORBAR_PAD_CM = 1.2     # room for tick numbers + label outside the bar


def content_bbox(plan, fw, fh):
    """Union of the map frame and every placed element, in frame cm.

    A colorbar's plan bbox is only the bar; its tick numbers and label sit
    outside it.  Pad the relevant side so an auto page does not clip them.
    Text layers are map coordinates and normally inside the frame; they are
    deliberately ignored.
    """
    boxes = [(0.0, 0.0, fw, fh)]
    for el in plan.get("elements", []):
        if not el.get("on", True):
            continue
        if not (el.get("anchor") and el.get("size_cm")):
            continue
        x0, y0, x1, y1 = element_bbox(el, fw, fh)
        if el.get("type") == "colorbar":
            w, h = el["size_cm"]
            if h >= w:                      # vertical: labels left/right
                if x0 >= fw:
                    x1 += COLORBAR_PAD_CM
                elif x1 <= 0:
                    x0 -= COLORBAR_PAD_CM
            else:                           # horizontal: labels below/above
                if y1 <= 0:
                    y0 -= COLORBAR_PAD_CM
                elif y0 >= fh:
                    y1 += COLORBAR_PAD_CM
        boxes.append((x0, y0, x1, y1))
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def page_layout(plan, fw, fh):
    """Return (PS_MEDIA, (xshift, yshift), (page_w, page_h), (content_w, content_h)).

    ``media="auto"`` makes the page exactly the frame+elements plus
    ``page_margin_cm`` on every side.  A fixed page (A4/letter) is kept but the
    figure is centred on it, so a plan that asks for A4 still looks composed.
    PyGMT's default one-inch page margin is bypassed by an explicit
    ``fig.shift_origin``; that also makes the lower-left page corner a known
    absolute origin for crop=False snapshots.
    """
    fig = plan.get("figure", {})
    media = fig.get("media", "auto")
    margin = float(fig.get("page_margin_cm", 1.5))
    x0, y0, x1, y1 = content_bbox(plan, fw, fh)
    cw, ch = x1 - x0, y1 - y0

    if media == "auto":
        pw, ph = cw + 2 * margin, ch + 2 * margin
        shift = (margin - x0, margin - y0)
        return f"{pw:g}cx{ph:g}c", shift, (pw, ph), (cw, ch)

    if media not in MEDIA_CM:
        raise ValueError(f"unsupported figure.media {media!r}; use 'auto', "
                         f"'A4' or 'letter'")
    pw, ph = MEDIA_CM[media]
    if pw < cw or ph < ch:
        raise ValueError(f"figure.media={media} is {pw:g}x{ph:g}cm but content "
                         f"is {cw:.2f}x{ch:.2f}cm; use media='auto'")
    shift = ((pw - cw) / 2 - x0, (ph - ch) / 2 - y0)
    return media, shift, (pw, ph), (cw, ch)


def emit_layer(layer, region, projection, out, indent="", base=None):
    """Emit one layer (and its CPT if needed) as PyGMT source lines."""
    base = pathlib.Path(base or ".")
    kind = layer["type"]
    reg = layer.get("region", region)
    proj = layer.get("projection", projection)
    lid = layer.get("id", kind)
    if kind != "raw":
        out.append(f"{indent}# --- layer {lid} ({kind})")
    if kind == "grdimage":
        cpt_lines, cpt_expr = emit_cpt(layer.get("cmap", "geo"), lid, out, indent)
        out.extend(cpt_lines)
        args = [f"grid={_data_path(layer['grid'], base)!r}", f"region={reg!r}", f"projection={proj!r}",
                f"cmap={cpt_expr}"]
        if layer.get("shading"):
            args.append(f"shading={layer['shading']!r}")
        out.append(f"{indent}fig.grdimage({', '.join(args)})")
    elif kind == "coast":
        args = [f"region={reg!r}", f"projection={proj!r}"]
        for key in ("shorelines", "water", "land", "borders",
                    "area_thresh", "resolution"):
            if layer.get(key) is not None:
                args.append(f"{key}={layer[key]!r}")
        out.append(f"{indent}fig.coast({', '.join(args)})")
    elif kind == "plot":
        args = [f"data={_data_path(layer['data'], base)!r}"]
        if layer.get("fill") is not None:
            args.append(f"fill={layer['fill']!r}")
        if layer.get("pen") is not None:
            args.append(f"pen={layer['pen']!r}")
        # no style == a line; style="" sends an empty -S and GMT draws nothing
        if layer.get("style"):
            args.append(f"style={layer['style']!r}")
        args += [f"region={reg!r}", f"projection={proj!r}"]
        out.append(f"{indent}fig.plot({', '.join(args)})")
    elif kind == "meca":
        # Focal mechanism: event is a PyGMT meca dict (for "aki": strike,
        # dip, rake, magnitude, longitude, latitude, depth).  ``scale`` is
        # GMT's -S; append +m to make every beachball the stated fixed size
        # instead of scaling its radius by magnitude.
        spec = layer.get("event", layer.get("spec"))
        args = [f"spec={spec!r}", f"scale={layer.get('scale', '1c')!r}"]
        if layer.get("convention") and not isinstance(spec, dict):
            args.append(f"convention={layer['convention']!r}")
        for key in ("component", "compression_fill", "extension_fill", "pen",
                    "outline", "nodal"):
            if layer.get(key) is not None:
                args.append(f"{key}={layer[key]!r}")
        args += [f"region={reg!r}", f"projection={proj!r}"]
        out.append(f"{indent}fig.meca({', '.join(args)})")
    elif kind == "histogram":
        # 1-D distribution: ``series`` is GMT's -T bin width (or
        # min/max/inc), ``histtype=0`` keeps the vertical axis in counts.
        # The plot background belongs to the frame (+g), not to this layer.
        args = [f"data={_data_path(layer['data'], base)!r}"]
        for key in ("series", "histtype", "fill", "pen", "bar_width",
                    "bar_offset", "center", "horizontal", "cumulative",
                    "distribution", "stairs", "annotate"):
            if layer.get(key) is not None:
                args.append(f"{key}={layer[key]!r}")
        if layer.get("frame") is not None:
            args.append(f"frame={normalize_frame(layer['frame'])!r}")
        args += [f"region={reg!r}", f"projection={proj!r}"]
        out.append(f"{indent}fig.histogram({', '.join(args)})")
    elif kind == "text":
        args = [f"x={layer['x']!r}", f"y={layer['y']!r}", f"text={layer['text']!r}",
                f"font={layer.get('font', '8p,Helvetica,black')!r}",
                f"justify={layer.get('justify', 'CM')!r}",
                f"region={reg!r}", f"projection={proj!r}"]
        out.append(f"{indent}fig.text({', '.join(args)})")
    elif kind == "frame":
        frame = normalize_frame(layer.get("frame", ["af", "WSne"]))
        out.append(f"{indent}fig.basemap(region={reg!r}, projection={proj!r}, "
                   f"frame={frame!r})")
    elif kind == "raw":
        code = layer.get("code")
        if not isinstance(code, str) or not code.strip():
            raise ValueError(f"raw layer {lid!r} needs a non-empty 'code' string")
        hit = [w for w in RAW_FORBIDDEN if w in code]
        if hit:
            raise ValueError(f"raw layer {lid!r} contains forbidden token "
                             f"{hit[0]!r}; a raw block may only draw")
        lines = textwrap.dedent(code).strip("\n").splitlines()
        if not lines[0].lstrip().startswith(("fig.", "pygmt.")):
            raise ValueError(f"raw layer {lid!r} must start with 'fig.' or "
                             f"'pygmt.'; got {lines[0].strip()!r}")
        out.append(f"{indent}# --- layer {lid} (raw, not measured)")
        if layer.get("note"):
            out.append(f"{indent}# {layer['note']}")
        out.extend(f"{indent}{line}" if line.strip() else "" for line in lines)
    else:
        raise ValueError(f"unsupported layer type: {kind}")


def _pos_expr(el, fw, fh):
    x, y = anchor_xy(el, fw, fh)
    return (f"Position(refpoint=({_g(round(x, 3))}, {_g(round(y, 3))}), "
            f"cstype='plotcoords', anchor={el['anchor'].upper()!r})")


def emit_element(el, region, projection, fw, fh, out, indent="", base=None):
    kind = el["type"]
    anchor = el["anchor"].upper() if el.get("anchor") else "-"
    out.append(f"{indent}# --- element {el['id']} ({kind}, anchor {anchor}, "
               f"offset {el.get('offset_cm', [0, 0])}, size {el.get('size_cm')})")
    if kind == "colorbar":
        cpt_lines, cpt_expr = emit_cpt(el.get("cpt", "geo"), el["id"], out, indent)
        out.extend(cpt_lines)
        out.append(
            f"{indent}fig.colorbar(cmap={cpt_expr}, "
            f"position={colorbar_position(el, fw, fh)!r}, "
            f"frame={el.get('frame', 'af')!r}, "
            f"H=True)  # -H: keep plan font sizes (GMT>=6.5 auto-scales)")
    elif kind == "text":
        out.append(
            f"{indent}fig.text(x={el['x']!r}, y={el['y']!r}, text={el['text']!r}, "
            f"font={el.get('font', '8p,Helvetica,black')!r}, "
            f"justify={el.get('justify', 'CM')!r}, "
            f"region={region!r}, projection={projection!r})")
    elif kind == "legend":
        spec = legend_spec(el)
        out.append(
            f"{indent}fig.legend(spec=io.StringIO({spec!r}), "
            f"position={_pos_expr(el, fw, fh)}, "
            f"width={_cm(el['size_cm'][0])!r}, box={el.get('box', True)!r})")
    elif kind == "scalebar":
        length = el.get("length", f"{_g(el['length_km'])}k")
        out.append(
            f"{indent}fig.scalebar(length={length!r}, "
            f"position={_pos_expr(el, fw, fh)}, "
            f"fancy={el.get('fancy', True)!r}, box={el.get('box', True)!r}, "
            f"label={el.get('label', False)!r})")
    elif kind == "northarrow":
        out.append(
            f"{indent}fig.directional_rose(position={_pos_expr(el, fw, fh)}, "
            f"width={_cm(el['size_cm'][0])!r}, fancy={el.get('fancy', 1)!r}, "
            f"labels={el.get('labels', False)!r})")
    elif kind == "inset":
        w, h = el["size_cm"]
        out.append(f"{indent}with fig.inset(position={_pos_expr(el, fw, fh)}, "
                   f"width={_cm(w)!r}, height={_cm(h)!r}, "
                   f"box={el.get('box', True)!r}):")
        for layer in el.get("layers", []):
            layer = dict(layer)
            layer.setdefault("region", el["region"])
            layer.setdefault("projection", el["projection"])
            emit_layer(layer, el["region"], el["projection"], out, indent + "    ", base)
    else:
        raise ValueError(f"unsupported element type: {kind}")


# --- script assembly -------------------------------------------------------

HEADER = '''#!/usr/bin/env python3
"""Generated by gmt_plot-plot/scripts/render_figure.py from plan.json.

plan     : {plan_path}
figure   : {final_path}
snapshots: {steps_dir}/NN_<id>.pdf
previews : {preview_dir}/contact.png + diff_NN_<id>.png (via preview.py)

This is plain PyGMT and meant to be edited.  Re-running render_figure.py
regenerates it (overwriting your changes); keep hand edits as a separate
copy if you want both.  After editing, run measure.py against manifest.json
to see how far the figure has drifted from plan.json, and preview.py on the
same manifest to see which step changed.
"""
import io
import json
import pathlib

import pygmt
from pygmt.params import Position

OUT = {out_expr}
STEPS = OUT / "steps"
CPT = OUT / "cpt"
STEPS.mkdir(parents=True, exist_ok=True)
CPT.mkdir(parents=True, exist_ok=True)
PLAN = pathlib.Path({plan_path!r})
PAGE_CM = {page_cm!r}

pygmt.config(
{config_lines}
)

# Coordinate conventions used below
#   * Position(refpoint=(x, y), cstype="plotcoords"): cm from the frame's
#     lower-left corner, y up.  This is the plan's anchor point.
#   * colorbar position "x<x0>c/<y0>c+jBL+w<length>c/<thickness>c": the bar's
#     lower-left corner; +h makes it horizontal; +mal moves annotations to
#     the other side (left of a vertical bar / above a horizontal one).
#   * each snap() is cumulative: step k minus step k-1 is exactly what step k
#     drew, which is how measure.py attributes defects to an element.
#   * the frame is drawn after the data layers so its annotations sit on top.
#
# Frame size from plan: {frame_cm}
# Page: {page_note}
# shift_origin below zeroes PyGMT's default one-inch page margin; the frame
# then sits at the planned offset inside a page of known absolute size.

fig = pygmt.Figure()
fig.shift_origin(xshift={xshift!r}, yshift={yshift!r})
manifest = []


def snap(idx, sid, kind):
    """Cumulative snapshot: step k minus k-1 is what step k drew."""
    name = f"{{idx:02d}}_{{sid}}.pdf"
    fig.savefig(STEPS / name, crop=False)
    manifest.append({{"index": idx, "id": sid, "kind": kind, "file": name}})

'''


def build_script(plan, outdir, final_name, plan_path, script_path):
    """plan -> standalone PyGMT source (the only render path)."""
    outdir = pathlib.Path(outdir)
    final = outdir / final_name
    if pathlib.Path(script_path).resolve().parent == outdir.resolve():
        out_expr = "pathlib.Path(__file__).resolve().parent"
    else:
        out_expr = f"pathlib.Path({str(outdir.resolve())!r})"

    base = plan["figure"].get("base_font_pt", 8)
    title = plan["figure"].get("title_pt", round(base * 1.25, 1))
    panel = plan["figure"].get("panel_label_pt", round(base * 1.3, 1))
    family = plan["figure"].get("cjk_font") or "Helvetica"
    fw, fh = plan["map"]["frame_cm"]
    media, (sx, sy), (pw, ph), (cw, ch) = page_layout(plan, fw, fh)
    cfg = [f"    PS_MEDIA={media!r},",
           "    MAP_FRAME_TYPE='plain',  # GMT 6.7 defaults to fancy (checkerboard)",
           f"    FONT_ANNOT_PRIMARY={f'{base}p,{family},black'!r},",
           f"    FONT_LABEL={f'{base}p,{family},black'!r},",
           f"    FONT_TITLE={f'{title}p,{family}-Bold,black'!r},",
           f"    FONT_HEADING={f'{panel}p,{family}-Bold,black'!r},"]

    body = ["", "# ================================================== layers", ""]
    region = plan["map"]["region"]
    projection = plan["map"]["projection"]

    idx = 0
    for layer in plan.get("layers", []):
        emit_layer(layer, region, projection, body, base=plan_path.parent)
        idx += 1
        body.append(f"snap({idx}, {layer.get('id', layer['type'])!r}, {layer['type']!r})")
        body.append("")

    body += ["# frame last among structure so annotations sit on top of the data",
             ""]
    emit_layer({"type": "frame", "region": region, "projection": projection,
                "frame": plan["map"].get("frame", ["af", "WSne"])},
               region, projection, body, base=plan_path.parent)
    idx += 1
    body.append(f"snap({idx}, 'frame', 'frame')")
    body += ["", "# ================================================ elements", ""]

    for el in plan.get("elements", []):
        if not el.get("on", True):
            body.append(f"# element {el['id']} is off in plan.json")
            body.append("")
            continue
        if el["type"] in PLAN_ONLY:
            body.append(f"# element {el['id']} ({el['type']}) is plan-only; "
                        "its markers come from a plot layer")
            body.append("")
            continue
        emit_element(el, region, projection, fw, fh, body, base=plan_path.parent)
        idx += 1
        body.append(f"snap({idx}, {el['id']!r}, {el['type']!r})")
        body.append("")

    body += [f"fig.savefig(OUT / {final_name!r}, crop=False)",
             "# crop=False keeps the page origin absolute; measure.py needs that.",
             "(OUT / 'manifest.json').write_text(json.dumps(",
             f"    {{'plan': str(PLAN), 'final': str(OUT / {final_name!r}),",
             f"     'page_cm': [round({pw:g}, 2), round({ph:g}, 2)],",
             "     'steps': manifest}, ensure_ascii=False, indent=2))",
             f"print('rendered', len(manifest), 'steps ->', OUT / {final_name!r})",
             ""]

    page_note = (f"{plan['figure'].get('media', 'auto')} {pw:.2f} x {ph:.2f} cm "
                 f"(content {cw:.2f} x {ch:.2f} cm, "
                 f"margin {plan['figure'].get('page_margin_cm', 1.5):g} cm)")
    header = HEADER.format(plan_path=str(pathlib.Path(plan_path).resolve()),
                           final_path=str(final.resolve()),
                           steps_dir=str(outdir.resolve() / "steps"),
                           preview_dir=str(outdir.resolve() / "preview"),
                           out_expr=out_expr,
                           config_lines="\n".join(cfg),
                           frame_cm=f"{fw:g} x {fh:g} cm",
                           page_cm=[round(pw, 2), round(ph, 2)],
                           page_note=page_note,
                           xshift=f"{sx:.3f}c", yshift=f"{sy:.3f}c")
    return header + "\n".join(body)


# --- entry point -----------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan", nargs="?")
    ap.add_argument("--outdir", default="build")
    ap.add_argument("--final", default="out.pdf")
    ap.add_argument("--script", default=None,
                    help="path of the generated script (default: <outdir>/gmt_plot.py)")
    ap.add_argument("--check", action="store_true",
                    help="write the script but do not execute GMT")
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 if the plan has unknown/unsupported keys")
    ap.add_argument("--list-support", action="store_true",
                    help="print supported layer/element types and keys")
    ap.add_argument("--no-preview", action="store_true",
                    help="do not rasterise steps into <outdir>/preview/")
    args = ap.parse_args()

    if args.list_support:
        print_support()
        return 0
    if not args.plan:
        ap.error("plan is required unless --list-support is used")

    plan_path = pathlib.Path(args.plan)
    plan = json.loads(plan_path.read_text())
    problems = lint_plan(plan)
    for p in problems:
        print(f"WARN {p}", file=sys.stderr)

    outdir = pathlib.Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "steps").mkdir(parents=True, exist_ok=True)

    script = pathlib.Path(args.script) if args.script else outdir / "gmt_plot.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    try:
        text = build_script(plan, outdir, args.final, plan_path, script)
    except ValueError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    script.write_text(text)

    if args.check:
        print(f"checked {script}: {len(problems)} warning(s), not executed")
        return 1 if (args.strict and problems) else 0

    # Run the generated source itself, with the file name attached so any
    # traceback points at a real line the user can edit.
    code = compile(text, str(script), "exec")
    exec(code, {"__name__": "__main__", "__file__": str(script)})
    print(f"script: {script}")

    if not args.no_preview:
        preview = pathlib.Path(__file__).with_name("preview.py")
        manifest = outdir / "manifest.json"
        if preview.exists() and manifest.exists():
            r = subprocess.run([sys.executable, str(preview),
                                "--manifest", str(manifest.resolve())],
                               capture_output=True, text=True)
            if r.returncode == 0:
                print(r.stdout.strip() or "preview: ok")
            else:
                tail = (r.stderr.strip().splitlines() or ["unknown error"])[-1]
                print(f"preview: skipped ({tail})", file=sys.stderr)
        else:
            print("preview: skipped (preview.py or manifest.json missing)",
                  file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())