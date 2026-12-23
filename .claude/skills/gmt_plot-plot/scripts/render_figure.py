#!/usr/bin/env python3
"""Turn plan.json into a readable PyGMT script, then run that script.

The script is the artefact, not a side effect: generation is the only render
path, so what you read in build/gmt_plot.py is exactly what produced the PDF.
Users are expected to hand-edit it -- perfect plans are not the goal.  The
generated script is standalone (plain pygmt, absolute/derived paths) and
writes the same step snapshots + manifest that measure.py consumes.

    python render_figure.py plan.json [--outdir build] [--final out.pdf]
                                       [--script PATH]

Writes:
    build/gmt_plot.py                 the script (executed by this command)
    build/steps/NN_<id>.pdf           cumulative snapshots, one per module
    build/manifest.json               id/kind/file per step
    build/out.pdf                     final figure (uncropped)

Re-running overwrites build/gmt_plot.py.  Keep hand edits as a separate copy
(e.g. gmt_plot_hand.py) if you need both.
"""
import argparse
import json
import pathlib
import sys

PLAN_ONLY = set()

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


def emit_layer(layer, region, projection, out, indent="", base=None):
    """Emit one layer (and its CPT if needed) as PyGMT source lines."""
    base = pathlib.Path(base or ".")
    kind = layer["type"]
    reg = layer.get("region", region)
    proj = layer.get("projection", projection)
    lid = layer.get("id", kind)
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

This is plain PyGMT and meant to be edited.  Re-running render_figure.py
regenerates it (overwriting your changes); keep hand edits as a separate
copy if you want both.  After editing, run measure.py against manifest.json
to see how far the figure has drifted from plan.json.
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

fig = pygmt.Figure()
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
    cfg = [f"    PS_MEDIA={'%r' % plan['figure'].get('media', 'A4')},",
           f"    FONT_ANNOT_PRIMARY={f'{base}p,Helvetica,black'!r},",
           f"    FONT_LABEL={f'{base}p,Helvetica,black'!r},",
           f"    FONT_TITLE={f'{title}p,Helvetica-Bold,black'!r},",
           f"    FONT_HEADING={f'{panel}p,Helvetica-Bold,black'!r},"]

    body = ["", "# ================================================== layers", ""]
    region = plan["map"]["region"]
    projection = plan["map"]["projection"]
    fw, fh = plan["map"]["frame_cm"]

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
             "     'steps': manifest}, ensure_ascii=False, indent=2))",
             f"print('rendered', len(manifest), 'steps ->', OUT / {final_name!r})",
             ""]

    header = HEADER.format(plan_path=str(pathlib.Path(plan_path).resolve()),
                           final_path=str(final.resolve()),
                           steps_dir=str(outdir.resolve() / "steps"),
                           out_expr=out_expr,
                           config_lines="\n".join(cfg),
                           frame_cm=f"{fw:g} x {fh:g} cm")
    return header + "\n".join(body)


# --- entry point -----------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--outdir", default="build")
    ap.add_argument("--final", default="out.pdf")
    ap.add_argument("--script", default=None,
                    help="path of the generated script (default: <outdir>/gmt_plot.py)")
    args = ap.parse_args()

    plan_path = pathlib.Path(args.plan)
    plan = json.loads(plan_path.read_text())
    outdir = pathlib.Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "steps").mkdir(parents=True, exist_ok=True)

    script = pathlib.Path(args.script) if args.script else outdir / "gmt_plot.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    text = build_script(plan, outdir, args.final, plan_path, script)
    script.write_text(text)

    # Run the generated source itself, with the file name attached so any
    # traceback points at a real line the user can edit.
    code = compile(text, str(script), "exec")
    exec(code, {"__name__": "__main__", "__file__": str(script)})
    print(f"script: {script}")


if __name__ == "__main__":
    main()