#!/usr/bin/env python3
"""Turn plan.json into a readable PyGMT script, then run that script.

The script is the artefact, not a side effect: generation is the only render
path, so what you read in build/plot.py is exactly what produced the PDF.
Users are expected to hand-edit it -- perfect plans are not the goal.  The
generated script is standalone (plain pygmt, chdir to the plan directory,
relative data paths) and writes the same step snapshots + manifest that
measure.py consumes.

    python render_figure.py plan.json [--outdir build] [--final out.pdf]
                                       [--script PATH] [--steps compact|full]
                                       [--check] [--strict]
                                       [--no-preview] [--no-measure]
    python render_figure.py --list-support

Writes:
    build/plot.py                     the deliverable script (executed here)
    build/steps/NN_<id>.pdf           cumulative measurement checkpoints
    build/preview/contact.png         all checkpoints tiled; diff_NN_<id>.png
                                      shows only what checkpoint NN added
    build/preview/lowres/final.png    final figure at 30 dpi for the first
                                      layout/colour self-check
    build/manifest.json               id/kind/file per step
    build/defects.json                measure.py summary (immediate gate)
    build/out.pdf                     final figure (uncropped; auto page = content + margin)

By default ``--steps compact`` writes one final data/frame checkpoint, one
snapshot per raw layer, and one snapshot per plan element.  It does not write
per-layer, per-subplot-panel or per-title snapshots; ``--steps full`` restores
the old complete evolution.  Step PDFs stay vector: they are consumed by
measure.py, while the 30 dpi PNG is the visual first-look artifact.

Re-running overwrites build/plot.py.  Put experiments/prototypes under
build/proto/ with --script build/proto/<name>.py so the deliverable stays
canonical.

Unknown plan keys are reported (``--strict`` makes them fatal) instead of being
silently dropped.  A ``raw`` layer is emitted verbatim and snapshotted, but has
no geometry contract (preflight R17 WARN).
"""
import argparse
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import textwrap
import traceback

# Sibling helper shared with audit_ogr_gmt.py.  importlib keeps this working
# both when render_figure.py is executed and when a test loads it by path.
_ogr_spec = importlib.util.spec_from_file_location(
    "ogr_gmt", pathlib.Path(__file__).with_name("ogr_gmt.py"))
ogr_gmt = importlib.util.module_from_spec(_ogr_spec)
_ogr_spec.loader.exec_module(ogr_gmt)

PLAN_ONLY = set()

# Fields each branch consumes.  Anything outside type+common+these is silently
# ignored by the emitter, so main() lints plans against this table instead.
COMMON_LAYER_KEYS = {"id", "type", "region", "projection"}
LAYER_KEYS = {
    "grdimage": {"grid", "cmap", "shading"},
    "coast": {"shorelines", "water", "land", "borders",
              "area_thresh", "resolution"},
    "plot": {"data", "fill", "pen", "style"},
    "categorical": {"data", "category_field", "cpt", "render", "pen",
                    "cpt_aliases", "missing_colour", "strict_categories"},
    "meca": {"event", "spec", "scale", "convention", "component",
             "compression_fill", "extension_fill", "pen", "outline", "nodal"},
    "histogram": {"data", "series", "histtype", "fill", "pen", "bar_width",
                  "bar_offset", "center", "horizontal", "cumulative",
                  "distribution", "stairs", "annotate", "frame"},
    "text": {"x", "y", "text", "font", "justify"},
    "frame": {"frame"},
    # Multi-panel: every panel gets its own frame and snapshot, laid out
    # row-major from the top-left.  rows/cols may be omitted when
    # layout.panels declares them; the two declarations must agree.
    "subplot": {"nrows", "ncols", "panels", "gap_cm"},
    # 3D: perspective and zsize fall back to plan.map.perspective/zsize.
    # G2/D1 are skipped by measure.py (no axis-aligned frame).
    "grdview": {"grid", "drape_grid", "cmap", "shading", "surftype",
                "perspective", "zsize", "zrange", "frame"},
    "plot3d": {"data", "style", "fill", "pen", "cmap", "perspective",
               "zsize", "zrange", "frame"},
    "raw": {"code", "note"},
}
COMMON_ELEMENT_KEYS = {"id", "type", "anchor", "offset_cm", "size_cm",
                       "on", "cells", "font_pt",
                       # multi-panel placement: `panel` is 1-based row-major,
                       # `shared` measures against the whole panel grid
                       "panel", "shared"}
ELEMENT_KEYS = {
    "colorbar": {"cpt", "label", "frame", "triangles"},
    "legend": {"items", "box", "symbol_gap_cm", "text_gap_cm"},
    "scalebar": {"length", "length_km", "fancy", "box", "label", "unit"},
    "northarrow": {"fancy", "labels"},
    "inset": {"region", "projection", "layers", "box"},
    "text": {"x", "y", "text", "font", "justify", "dense_ok"},
    # A boxed "(a)"-style tag that lives at a frame corner rather than at map
    # coordinates.  Position comes from anchor+offset_cm, so the same numbers
    # preflight and measure use; no size_cm is needed (GMT sizes the box).
    "panel_label": {"text", "font", "box", "fill", "pen", "clearance"},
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
            if kind == "colorbar" and item.get("triangles", False) not in TRIANGLE_VALUES:
                out.append(f"{noun} {item.get('id', '?')!r} (colorbar): "
                           f"triangles must be false/true/'b'/'f', got "
                           f"{item.get('triangles')!r} -- ignored by the renderer")
            extra = sorted(set(item) - common - table[kind])
            for key in extra:
                out.append(f"{noun} {item.get('id', '?')!r} ({kind}): "
                           f"unknown key {key!r} -- ignored by the renderer")
            if kind == "subplot":
                for panel in item.get("panels") or []:
                    inner = panel.get("layer") if isinstance(panel, dict) else None
                    if not isinstance(inner, dict):
                        continue
                    ikind = inner.get("type")
                    if ikind not in table:
                        out.append(f"subplot {item.get('id', '?')!r} panel "
                                   f"{panel.get('id', '?')!r}: unsupported "
                                   f"layer type {ikind!r}")
                        continue
                    for key in sorted(set(inner) - common - table[ikind]):
                        out.append(f"subplot {item.get('id', '?')!r} panel "
                                   f"{panel.get('id', '?')!r} ({ikind}): "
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


TRIANGLE_VALUES = {False: None, True: "both", "both": "both",
                   "b": "background", "f": "foreground"}


def colorbar_triangle_kwargs(el):
    """Map plan ``triangles`` to PyGMT flags (default: no end triangles).

    GMT only draws the under/over triangles with ``-D+e``; PyGMT exposes that
    as ``bg_triangle``/``fg_triangle`` (default False).  The plan says which
    ends are meaningful: ``true``/``"both"``, ``"b"``, ``"f"``, or false.
    """
    value = el.get("triangles", False)
    mode = TRIANGLE_VALUES.get(value)
    if value not in TRIANGLE_VALUES:
        raise ValueError(
            f"colorbar {el.get('id', '?')!r}: triangles must be "
            f"false/true/'b'/'f', got {value!r}")
    if mode == "both":
        return ", bg_triangle=True, fg_triangle=True"
    if mode == "background":
        return ", bg_triangle=True"
    if mode == "foreground":
        return ", fg_triangle=True"
    return ""


def legend_spec(el):
    """Plan items -> GMT legend spec text (modern format).

    ``S [<dx1>] <symbol> <size> <fill> <pen> [<dx2>] <text>``
    """
    gap1 = el.get("symbol_gap_cm", 0.15)
    lines = []
    for it in el["items"]:
        sym = it.get("symbol", "c")
        size_val = float(it.get("size_cm", 0.25))
        size = _cm(size_val)
        fill = it.get("fill", "black")
        pen = it.get("pen", "0.5p")
        # GMT measures dx2 from the symbol centre, not its right edge; add
        # half the symbol so the text never starts inside the swatch.
        gap2 = el.get("text_gap_cm", 0.2 + size_val / 2)
        lines.append(f"S {_cm(gap1)} {sym} {size} {fill} {pen} {_cm(gap2)} {it['text']}")
    return "\n".join(lines) + "\n"


def frame_with_graticule_labels(frame, plan):
    """Add automatic annotations when a native Oa plan declared a graticule.

    ``map.graticule`` is only consumed by the resampling fallback, whose frame
    is deliberately plain (``["wsne"]``) because the renderer draws the
    projected graticule itself.  A native frame uses GMT's own annotations, so
    a plan that wrote ``frame=["wsne"]`` for the fallback would lose its
    longitude/latitude labels once native is chosen.  Honour
    ``map.graticule.labels`` by adding ``"af"`` when no axis item enables
    annotations.
    """
    spec = (plan.get("map") or {}).get("graticule")
    if not (isinstance(spec, dict) and spec.get("labels")):
        return frame
    axes = [frame] if isinstance(frame, str) else list(frame)
    if any(not item.startswith("+") and "a" in item for item in axes):
        return frame
    # A fallback plan writes lowercase sides (``wsne``), which frame the map
    # without annotations; uppercase W/S is what the native reference uses.
    extras = [item for item in axes
              if item.startswith("+") or set(item.lower()) - set("wsne")]
    return ["af", "WSne", *extras]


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
    """Plan-relative path -> path relative to the plan directory.

    The generated script chdirs to BASE (the plan directory) before drawing,
    so passing a relative path here is both portable and immune to GMT's
    long-absolute-input-path bug (observed with a ~130-character grid path
    plus -I+d: "*** stack smashing detected ***").  @remote and URL values
    are passed through untouched.
    """
    if not isinstance(value, str) or value.startswith("@") or "://" in value:
        return value
    p = pathlib.Path(value)
    if not p.is_absolute():
        return str(p)
    try:
        return os.path.relpath(p, base)
    except ValueError:          # different drive on Windows
        return str(p)


def _abs_path(value, base):
    """Plan path -> absolute, for reads/writes done *at generation time*.

    The emitted script uses _data_path (relative, after chdir); the generator
    itself may run from another cwd, so audits and file writes need this.
    """
    if not isinstance(value, str) or value.startswith("@") or "://" in value:
        return value
    p = pathlib.Path(value)
    return p if p.is_absolute() else (base / p).resolve()




def panel_grid(layer, layout):
    """Return (rows, cols, gap_x_cm, gap_y_cm) for a subplot layer.

    ``layout.panels`` is the measurement contract (preflight/measure read
    it), so it wins when both are declared; the layer's nrows/ncols are
    checked against it instead of silently producing a different grid.
    """
    panels = (layout or {}).get("panels") if isinstance(layout, dict) else None
    rows = cols = None
    gap = 0.0
    if isinstance(panels, dict):
        rows, cols = panels.get("rows"), panels.get("cols")
        gap = panels.get("gap_cm", 0.0)
    lrows = layer.get("nrows")
    lcols = layer.get("ncols")
    if rows is None:
        rows = lrows
    if cols is None:
        cols = lcols
    if not isinstance(rows, int) or not isinstance(cols, int) \
            or rows < 1 or cols < 1:
        raise ValueError(
            f"subplot layer {layer.get('id', '?')!r} needs positive integer "
            "nrows/ncols (or layout.panels.rows/cols)")
    if lrows is not None and lrows != rows:
        raise ValueError(f"subplot layer nrows={lrows} disagrees with "
                         f"layout.panels.rows={rows}")
    if lcols is not None and lcols != cols:
        raise ValueError(f"subplot layer ncols={lcols} disagrees with "
                         f"layout.panels.cols={cols}")
    layer_gap = layer.get("gap_cm")
    if layer_gap is not None:
        if isinstance(layer_gap, (int, float)):
            gap = layer_gap
        else:
            gap = layer_gap
    gx, gy = ((float(gap), float(gap)) if isinstance(gap, (int, float))
              else (float(gap[0]), float(gap[1])))
    items = layer.get("panels")
    if not isinstance(items, list) or len(items) != rows * cols:
        raise ValueError(
            f"subplot layer {layer.get('id', '?')!r} has "
            f"{len(items) if isinstance(items, list) else 'no'} panels; "
            f"{rows}x{cols} needs {rows * cols}")
    return rows, cols, gx, gy


def panel_offset(index, rows, cols, fw, fh, gx, gy):
    """0-based row-major index -> (x, y) frame origin in cm, y up.

    Panel 1 is top-left; the overall grid's lower-left corner is (0, 0).
    """
    row, col = divmod(index, cols)
    return col * (fw + gx), (rows - 1 - row) * (fh + gy)


def zsize_cm(value, default=3.0):
    """'3c' / '1.2i' / 3 -> vertical axis length in cm."""
    if isinstance(value, (int, float)):
        return float(value)
    m = re.match(r"\s*([0-9.]+)\s*([ci]?)", str(value or ""))
    if not m:
        return default
    v = float(m.group(1))
    return v * 2.54 if m.group(2) == "i" else v


def projection_footprint(projection, default=(8.0, 8.0)):
    """Rough flat footprint (cm) from 'M8c' / 'X10c/8c'; 3D page padding only."""
    m = re.match(r"\s*[A-Za-z]+([0-9.]+)c(?:/([0-9.]+)c)?", str(projection or ""))
    if not m:
        return default
    w = float(m.group(1))
    h = float(m.group(2)) if m.group(2) else w
    return (w, h)


OBLIQUE_RE = re.compile(r"\s*[Oo][Aa]")


def _region_4(region):
    """(lon0, lon1, lat0, lat1) from a plan region; oblique needs 2-D only."""
    if isinstance(region, str):
        parts = [p for p in re.split(r"[/,\s]+", region.strip()) if p]
        if len(parts) < 4:
            raise ValueError(f"oblique map region must be lon0/lon1/lat0/lat1; "
                             f"got {region!r}")
        vals = [float(p) for p in parts[:4]]
    elif isinstance(region, (list, tuple)) and len(region) >= 4:
        vals = [float(v) for v in region[:4]]
    else:
        raise ValueError(f"oblique map region must be a 4-element list or "
                         f"'lon0/lon1/lat0/lat1'; got {region!r}")
    lon0, lon1, lat0, lat1 = vals
    if not (lon1 > lon0 and lat1 > lat0):
        raise ValueError(f"oblique map region is not increasing: {region!r}")
    return lon0, lon1, lat0, lat1


def oblique_frame(region, projection, samples=90):
    """Projected frame and axis flips for an Oblique Mercator map.

    Used by the resampling fallback (``map.oblique_mode: "resample"``).  The
    native path instead asks GMT for a rectangular ``-R...+r`` frame, which
    measure.py can anchor directly.  For the fallback we sample the region
    boundary, project it once at generation time, and let the generated script
    resample grids onto this rectangle.

    Oa's projected axes do not always point east/north: at azimuth 292 the
    x axis runs west and y runs south, so a raw bbox renders the map 180
    degrees rotated.  Project a centre point plus a small east/north step,
    then return ``flip = (sx, sy)`` such that display coordinates
    ``(sx*x, sy*y)`` are east-right and north-up.  The returned bbox is
    already in those display coordinates.
    """
    if shutil.which("gmt") is None:
        raise ValueError(
            "oblique Mercator needs the gmt CLI on PATH to compute the "
            "projected frame; activate the GMT environment")
    lon0, lon1, lat0, lat1 = _region_4(region)
    pts = []
    for i in range(samples + 1):
        f = i / samples
        lon, lat = lon0 + (lon1 - lon0) * f, lat0 + (lat1 - lat0) * f
        pts += [(lon, lat0), (lon, lat1),
                (lon0, lat0 + (lat1 - lat0) * f),
                (lon1, lat0 + (lat1 - lat0) * f)]
    lonc, latc = 0.5 * (lon0 + lon1), 0.5 * (lat0 + lat1)
    dlon = max(1e-4, 0.01 * (lon1 - lon0))
    dlat = max(1e-4, 0.01 * (lat1 - lat0))
    # Keep the probe inside the region even for a very small region.
    east = min(lon1, lonc + dlon)
    north = min(lat1, latc + dlat)
    pts += [(lonc, latc), (east, latc), (lonc, north)]
    text = "\n".join(f"{x:.8f} {y:.8f}" for x, y in pts) + "\n"
    r = subprocess.run(
        ["gmt", "mapproject", f"-J{projection}",
         f"-R{lon0}/{lon1}/{lat0}/{lat1}"],
        input=text, capture_output=True, text=True)
    if r.returncode or not r.stdout.strip():
        tail = (r.stderr.strip().splitlines() or ["no output"])[-1]
        raise ValueError(
            f"cannot project oblique region {region!r} with -J{projection}: "
            f"{tail}")
    rows = []
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            rows.append((float(parts[0]), float(parts[1])))
    if len(rows) < 3:
        raise ValueError(f"oblique projection returned no points for {region!r}")
    (xc, yc), (xe, _ye), (_xn, yn) = rows[-3:]
    sx = -1.0 if xe < xc else 1.0
    sy = -1.0 if yn < yc else 1.0
    xs = [sx * x for x, _ in rows]
    ys = [sy * y for _, y in rows]
    return (min(xs), max(xs), min(ys), max(ys)), (sx, sy)


def oblique_bbox(region, projection, samples=90):
    """Backward-compatible wrapper returning the display-coordinate bbox."""
    return oblique_frame(region, projection, samples)[0]


def oblique_native_region(region):
    """`-R` string for a native oblique frame: west/south/east/north + ``+r``.

    GMT's ``+r`` means the four values are the lower-left (west/south) and
    upper-right (east/north) corners of the rectangular map area.  The order
    is therefore W/S/E/N, not the usual geographic W/E/S/N.  This is the
    native way to get a rectangular oblique frame that fills with data;
    ``-Rwest/east/south/north+r`` is invalid because the third value becomes
    the south boundary.
    """
    lon0, lon1, lat0, lat1 = _region_4(region)
    return f"{lon0:g}/{lat0:g}/{lon1:g}/{lat1:g}+r"


def _oblique_projection_edit(projection, azimuth=None, width=None):
    """Return an Oa projection with a replaced azimuth/width, or None.

    Accepts both the 4-field form ``Oa<lon>/<lat>/<az>/<width>`` and the
    5-field form with an explicit map scale before the width.
    """
    m = re.match(r"^\s*(O[aA])(.*)$", str(projection))
    if not m:
        return None
    code, rest = m.groups()
    parts = rest.split("/")
    if len(parts) not in (4, 5):
        return None
    if azimuth is not None:
        parts[2] = f"{azimuth:.6f}".rstrip("0").rstrip(".")
    if width is not None:
        parts[-1] = f"{float(width):g}c"
    return code + "/".join(parts)


def _oblique_native_size(region, projection):
    """(width, height) in cm of a native ``-R...+r`` oblique frame.

    With ``+r`` the region is a rectangle in the oblique map plane, so the
    upper-right corner projects to the frame's width and height.  GMT scales
    by the projection's width; the height follows from region + azimuth.
    """
    if shutil.which("gmt") is None:
        raise ValueError(
            "oblique Mercator needs the gmt CLI on PATH to size the native "
            "frame; activate the GMT environment")
    lon0, lon1, lat0, lat1 = _region_4(region)
    native = oblique_native_region(region)
    text = f"{lon1:.8f} {lat1:.8f}\n"
    r = subprocess.run(
        ["gmt", "mapproject", f"-J{projection}", f"-R{native}"],
        input=text, capture_output=True, text=True, timeout=20)
    if r.returncode or not r.stdout.strip():
        tail = (r.stderr.strip().splitlines() or ["no output"])[-1]
        raise ValueError(
            f"cannot size native oblique frame {native!r} with "
            f"-J{projection}: {tail}")
    parts = r.stdout.split()[-2:]
    return float(parts[0]), float(parts[1])


def oblique_native_frame(region, projection, fw, fh, tol=0.02):
    """Fit a native ``-R...+r`` frame to ``fw`` x ``fh`` cm.

    GMT's oblique rectangle has a fixed width but a height set by the region
    and azimuth.  When the plan's requested azimuth does not produce the
    requested height, search a few degrees around it (the plan usually says
    "about N degrees").  If no azimuth fits, return None so the caller can
    fall back to the resampling path.

    Returns ``{"region", "projection", "azimuth", "height"}`` or None.
    """
    base = _oblique_projection_edit(projection, width=fw)
    if base is None:
        return None
    parts = base[2:].split("/")
    az0 = float(parts[2])

    def height(az):
        proj = _oblique_projection_edit(base, azimuth=az)
        return _oblique_native_size(region, proj)[1]

    try:
        y0 = height(az0)
    except ValueError:
        return None
    if abs(y0 - fh) <= tol:
        return {"region": oblique_native_region(region),
                "projection": base, "azimuth": az0, "height": y0}

    lo, hi = az0 - 10.0, az0 + 10.0
    try:
        ylo, yhi = height(lo), height(hi)
    except ValueError:
        return None
    if not (min(ylo, yhi) - tol <= fh <= max(ylo, yhi) + tol):
        return None
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        ym = height(mid)
        if abs(ym - fh) <= 0.002:
            break
        if (ylo - fh) * (ym - fh) <= 0:
            hi, yhi = mid, ym
        else:
            lo, ylo = mid, ym
    az = 0.5 * (lo + hi)
    proj = _oblique_projection_edit(base, azimuth=az)
    try:
        got = _oblique_native_size(region, proj)
    except ValueError:
        return None
    # Width comes from the projection; only accept a frame that matches the
    # planned panel width as well as its height.
    if abs(got[0] - fw) > 0.15 or abs(got[1] - fh) > max(tol, 0.05):
        return None
    return {"region": oblique_native_region(region),
            "projection": proj, "azimuth": az, "height": got[1]}


def oblique_graticule_spec(plan, region):
    """Graticule spacing/style for an oblique map, or None to disable it.

    Oa frames are drawn in projected coordinates, so GMT's automatic ``-Baf``
    annotations cannot label them.  The resampler therefore draws a graticule
    from lon/lat lines projected at runtime and labels the frame edges.
    Defaults are 10-degree meridians and 5-degree parallels, widened for very
    large regions; ``map.graticule`` can override ``lon``, ``lat``, ``pen``,
    ``labels`` and ``font``, or be ``false`` to turn the graticule off.
    """
    cfg = plan["map"].get("graticule")
    if cfg is False:
        return None
    if cfg is None:
        cfg = {}
    if not isinstance(cfg, dict):
        raise ValueError("map.graticule must be an object or false")
    lon0, lon1, lat0, lat1 = _region_4(region)
    span_lon, span_lat = lon1 - lon0, lat1 - lat0
    lon_step = cfg.get("lon")
    if lon_step is None:
        lon_step = 10 if span_lon <= 90 else 20 if span_lon <= 180 else 30
    lat_step = cfg.get("lat")
    if lat_step is None:
        lat_step = 5 if span_lat <= 30 else 10
    lon_step, lat_step = float(lon_step), float(lat_step)
    if lon_step <= 0 or lat_step <= 0:
        raise ValueError("map.graticule step must be positive")
    return {"lon": lon_step, "lat": lat_step,
            "pen": str(cfg.get("pen", "0.15p,gray55")),
            "labels": bool(cfg.get("labels", True)),
            "font": str(cfg.get("font", "8p,Helvetica,black"))}


OBLIQUE_HELP = '''
# --- oblique Mercator resampling fallback -----------------------------------
# GMT's Oblique Mercator frame is rotated; measure.py needs a rectangular
# frame, so each geographic grid is sampled onto the projected rectangle and
# drawn with an ordinary X projection.  Paths stay relative to BASE.
OBLIQUE_PROJ = {proj!r}                 # source projection (Oa...)
OBLIQUE_GEO_REGION = {geo_region!r}     # geographic sampling region
OBLIQUE_GEO_BOUNDS = {geo_bounds!r}     # lon0, lon1, lat0, lat1
OBLIQUE_BBOX = {bbox!r}                 # display x0,x1,y0,y1 (cm)
OBLIQUE_FLIP = {flip!r}                 # display = (flip[0]*x, flip[1]*y)
OBLIQUE_NX = {nx}
OBLIQUE_GRATICULE = {graticule!r}       # None or lon/lat step + pen + labels


def oblique_gmt(args, text=None):
    """Run gmt non-interactively; return stdout or raise the last error line."""
    import subprocess
    r = subprocess.run(["gmt", *args], input=text, text=True,
                       capture_output=True)
    if r.returncode:
        tail = (r.stderr.strip().splitlines() or ["unknown error"])[-1]
        raise RuntimeError("gmt " + args[0] + " failed: " + tail)
    return r.stdout


def oblique_display(x, y):
    """Projection coordinates -> display coordinates (east right, north up)."""
    return (OBLIQUE_FLIP[0] * x, OBLIQUE_FLIP[1] * y)


def oblique_project(pairs):
    """lon/lat pairs -> display coordinates (cm) on the oblique map plane."""
    text = "\\n".join(f"{{lon:.8f}} {{lat:.8f}}" for lon, lat in pairs) + "\\n"
    out = oblique_gmt(["mapproject", "-J" + OBLIQUE_PROJ,
                       "-R" + OBLIQUE_GEO_REGION], text)
    rows = []
    for line in out.splitlines():
        cols = line.split()
        if len(cols) >= 2:
            rows.append(oblique_display(float(cols[0]), float(cols[1])))
    return rows


def oblique_grid(src, dst):
    """Sample a geographic grid onto the oblique map plane (cm units).

    The projected bounding box also covers the empty corners outside the
    rotated quadrilateral.  Points whose inverse lon/lat fall outside the
    geographic region are written as NaN so those corners stay blank instead
    of sampling a source grid that extends beyond the region.
    """
    import tempfile

    x0, x1, y0, y1 = OBLIQUE_BBOX
    sx, sy = OBLIQUE_FLIP
    lon0, lon1, lat0, lat1 = OBLIQUE_GEO_BOUNDS
    ny = max(2, int(round(OBLIQUE_NX * (y1 - y0) / (x1 - x0))))
    xs = [x0 + i * (x1 - x0) / (OBLIQUE_NX - 1) for i in range(OBLIQUE_NX)]
    ys = [y0 + j * (y1 - y0) / (ny - 1) for j in range(ny)]
    points = [(x, y) for y in ys for x in xs]
    # Sample the display rectangle, but ask mapproject for the projection
    # coordinates it actually understands: display = (sx*x, sy*y).
    proj_xy = "\\n".join(f"{{sx*x:.6f}} {{sy*y:.6f}}" for x, y in points) + "\\n"

    def inside(lon, lat):
        # mapproject may return the region's longitudes as -180..180.
        for shift in (-360.0, 0.0, 360.0):
            if lon0 <= lon + shift <= lon1 and lat0 <= lat <= lat1:
                return True
        return False

    lonlat = oblique_gmt(["mapproject", "-J" + OBLIQUE_PROJ, "-I",
                          "-R" + OBLIQUE_GEO_REGION], proj_xy)
    ll = lonlat.splitlines()

    # mapproject may return a longitude in the other convention (-140 vs 220).
    # Move each longitude into the source grid's x range before grdtrack,
    # otherwise valid points look "outside the grid" and become NaN.
    info = oblique_gmt(["grdinfo", "-C", str(src)]).split()
    gx0, gx1 = float(info[1]), float(info[2])

    def grid_lon(lon):
        for shift in (0.0, 360.0, -360.0):
            if gx0 <= lon + shift <= gx1:
                return lon + shift
        return lon

    norm = []
    for line in ll:
        cols = line.split()
        norm.append(f"{{grid_lon(float(cols[0])):.8f}} {{cols[1]}}"
                    if len(cols) >= 2 else line)
    # -N keeps one output line per input point (NaN outside the grid);
    # without it grdtrack drops points and the rows misalign.
    sampled = oblique_gmt(["grdtrack", "-N", "-G" + str(src)],
                          "\\n".join(norm) + "\\n")
    zz = sampled.splitlines()
    rows = []
    for i, (x, y) in enumerate(points):
        z = "nan"
        if i < len(ll) and i < len(zz):
            lo, la = (float(v) for v in ll[i].split()[:2])
            cols = zz[i].split()
            if len(cols) >= 3 and inside(lo, la):
                z = cols[2]
        rows.append(f"{{x:.6f}} {{y:.6f}} {{z}}")
    with tempfile.TemporaryDirectory() as tmp:
        xyz = pathlib.Path(tmp) / "samples.xyz"
        xyz.write_text("\\n".join(rows) + "\\n")
        region = "-R{{:.6f}}/{{:.6f}}/{{:.6f}}/{{:.6f}}".format(x0, x1, y0, y1)
        oblique_gmt(["xyz2grd", str(xyz), region,
                     "-I{{}}+/{{}}+".format(OBLIQUE_NX, ny), "-G" + str(dst)])
    return str(dst)


def oblique_clip_segment(seg, box):
    """Liang-Barsky clip of one segment to (xmin, xmax, ymin, ymax)."""
    x0, y0, x1, y1 = seg
    xmin, xmax, ymin, ymax = box
    dx, dy = x1 - x0, y1 - y0
    p = (-dx, dx, -dy, dy)
    q = (x0 - xmin, xmax - x0, y0 - ymin, ymax - y0)
    u1, u2 = 0.0, 1.0
    for pi, qi in zip(p, q):
        if pi == 0:
            if qi < 0:
                return None
        else:
            t = qi / pi
            if pi < 0:
                if t > u2:
                    return None
                if t > u1:
                    u1 = t
            else:
                if t < u1:
                    return None
                if t < u2:
                    u2 = t
    return (x0 + u1 * dx, y0 + u1 * dy, x0 + u2 * dx, y0 + u2 * dy)


def oblique_clip_polyline(pts, box):
    """Clip a projected polyline to the frame; return drawable segments."""
    segs, cur = [], []
    for a, b in zip(pts[:-1], pts[1:]):
        c = oblique_clip_segment((a[0], a[1], b[0], b[1]), box)
        if c is None:
            if cur:
                segs.append(cur)
                cur = []
            continue
        start, end = (c[0], c[1]), (c[2], c[3])
        if cur and abs(cur[-1][0] - start[0]) < 1e-6 \\
                and abs(cur[-1][1] - start[1]) < 1e-6:
            cur.append(end)
        else:
            if cur:
                segs.append(cur)
            cur = [start, end]
    if cur:
        segs.append(cur)
    return segs


def oblique_crossings(pts, box, edge):
    """Where a projected polyline crosses one edge of the frame."""
    xmin, xmax, ymin, ymax = box
    hits = []
    for (xa, ya), (xb, yb) in zip(pts[:-1], pts[1:]):
        if edge in ("left", "right"):
            xline = xmin if edge == "left" else xmax
            if xa != xb and (xa - xline) * (xb - xline) <= 0:
                t = (xline - xa) / (xb - xa)
                yy = ya + t * (yb - ya)
                if ymin - 1e-6 <= yy <= ymax + 1e-6:
                    hits.append((xline, yy))
        else:
            yline = ymin if edge == "bottom" else ymax
            if ya != yb and (ya - yline) * (yb - yline) <= 0:
                t = (yline - ya) / (yb - ya)
                xx = xa + t * (xb - xa)
                if xmin - 1e-6 <= xx <= xmax + 1e-6:
                    hits.append((xx, yline))
    return hits


def oblique_lon_label(lon):
    v = ((lon + 180.0) % 360.0) - 180.0
    if abs(v) < 1e-9:
        return "0°"
    if abs(abs(v) - 180.0) < 1e-9:
        return "180°"
    return f"{{abs(v):g}}°{{'E' if v > 0 else 'W'}}"


def oblique_lat_label(lat):
    if abs(lat) < 1e-9:
        return "0°"
    return f"{{abs(lat):g}}°{{'N' if lat > 0 else 'S'}}"


def oblique_graticule(fig, width, height):
    """Project and draw the lon/lat graticule; label bottom and left edges.

    Top/right labels are intentionally skipped: they are the ones most likely
    to collide with a figure title or a right-side colour bar.
    """
    spec = OBLIQUE_GRATICULE
    if not spec:
        return
    import math

    lon0, lon1, lat0, lat1 = OBLIQUE_GEO_BOUNDS
    box = OBLIQUE_BBOX
    xmin, xmax, ymin, ymax = box
    # Data-coordinate units are not page cm: convert the 0.14/0.18 cm text
    # offsets and the 0.55 cm collision radius through the frame scale.
    px = width / (xmax - xmin)
    py = height / (ymax - ymin)
    # Sample well past the geographic region: a meridian must reach the
    # bottom of the projected frame even when that edge is far south of the
    # data (at 220E the bottom edge is around 10N).
    lat_pad = max(2.0 * (lat1 - lat0), 20.0)
    lon_pad = max(2.0 * (lon1 - lon0), 20.0)
    la0, la1 = max(-89.0, lat0 - lat_pad), min(89.0, lat1 + lat_pad)
    lo0, lo1 = lon0 - lon_pad, lon1 + lon_pad
    labels = []

    def draw(pts):
        for seg in oblique_clip_polyline(pts, box):
            if len(seg) >= 2:
                fig.plot(x=[p[0] for p in seg], y=[p[1] for p in seg],
                         region=box, projection=f"X{{width}}c/{{height}}c",
                         pen=spec["pen"], no_clip=False)

    step = float(spec["lon"])
    v = math.ceil((lon0 - 1e-9) / step) * step
    while v <= lon1 + 1e-9:
        pts = oblique_project([(v, la0 + (la1 - la0) * i / 240.0)
                               for i in range(241)])
        if abs(v - lon0) > 1e-6 and abs(v - lon1) > 1e-6:
            draw(pts)  # skip the edge meridian so the frame stays crisp
        if spec["labels"]:
            # Bottom edge only: a top fallback would put labels next to the
            # title, and mixing edges makes the sequence read out of order.
            hits = oblique_crossings(pts, box, "bottom")
            if hits:
                labels.append((hits[0][0], ymin - 0.18 / py,
                               oblique_lon_label(v), "TC"))
        v += step

    step = float(spec["lat"])
    v = math.ceil((lat0 - 1e-9) / step) * step
    while v <= lat1 + 1e-9:
        pts = oblique_project([(lo0 + (lo1 - lo0) * i / 240.0, v)
                               for i in range(241)])
        if abs(v - lat0) > 1e-6 and abs(v - lat1) > 1e-6:
            draw(pts)
        if spec["labels"]:
            # Left edge only.  A parallel that exits at the bottom (20N in a
            # Hawaii frame) has no left crossing; leaving it unlabelled is
            # better than pinning its right-edge y onto the left edge, which
            # makes the latitude sequence look reversed.
            hits = oblique_crossings(pts, box, "left")
            if hits:
                labels.append((xmin - 0.14 / px, hits[0][1],
                               oblique_lat_label(v), "MR"))
        v += step

    clean = []
    for x, y, text, justify in labels:
        if all(abs(x - a) * px > 0.55 or abs(y - b) * py > 0.55
               for a, b, _, _ in clean):
            clean.append((x, y, text, justify))
    for x, y, text, justify in clean:
        fig.text(x=x, y=y, text=text, font=spec["font"], justify=justify,
                 region=box, projection=f"X{{width}}c/{{height}}c",
                 no_clip=True)
'''


def layout_extent(plan, fw, fh):
    """Total panel-grid width/height, or None without layout.panels."""
    panels = (plan.get("layout") or {}).get("panels")
    if not isinstance(panels, dict):
        return None
    rows, cols = panels.get("rows"), panels.get("cols")
    if not isinstance(rows, int) or not isinstance(cols, int) \
            or rows < 1 or cols < 1:
        return None
    gap = panels.get("gap_cm", 0.0)
    gx, gy = ((float(gap), float(gap)) if isinstance(gap, (int, float))
              else (float(gap[0]), float(gap[1])))
    return (cols * fw + (cols - 1) * gx, rows * fh + (rows - 1) * gy)


# --- page geometry ---------------------------------------------------------

# Page sizes in cm.  "auto" is not here: it is derived from the content.
MEDIA_CM = {"A4": (21.0, 29.7), "letter": (21.59, 27.94)}


COLORBAR_PAD_CM = 1.2     # room for tick numbers + label outside the bar

# One line of title/subtitle text, in cm.  PyGMT/GMT line spacing is ~1.32x
# the font size; the page reserve is deliberately a little generous.
PT_TO_LINE_CM = 1.32 * 2.54 / 72.0


def figure_title_lines(plan):
    """Shared figure title/subtitle as bottom-to-top drawable lines.

    ``figure.title`` and ``figure.subtitle`` are page-level furniture: they are
    centred above the whole panel grid (or the single frame), not attached to a
    map frame, so an oblique projection or a subplot never has to fake map
    coordinates for them.  Return [] when neither is set.
    """
    fig = plan.get("figure") or {}
    title = fig.get("title")
    subtitle = fig.get("subtitle")
    if not title and not subtitle:
        return []
    base = float(fig.get("base_font_pt", 8.0))
    title_pt = float(fig.get("title_pt", round(base * 1.25, 1)))
    subtitle_pt = float(fig.get("subtitle_pt", round(title_pt * 0.8, 1)))
    lines = []
    if subtitle:
        lines.append({"kind": "subtitle", "text": str(subtitle),
                      "font_pt": subtitle_pt})
    if title:
        lines.append({"kind": "title", "text": str(title),
                      "font_pt": title_pt})
    return lines


def title_reserve_cm(plan):
    """Vertical room the page must leave above the content for the title."""
    lines = figure_title_lines(plan)
    if not lines:
        return 0.0
    fig = plan.get("figure") or {}
    gap = float(fig.get("title_gap_cm", 0.35))
    return gap + sum(ln["font_pt"] * PT_TO_LINE_CM for ln in lines)


def content_bbox(plan, fw, fh, extent=None, reserve_title=True):
    """Union of the map frame and every placed element, in frame cm.

    A colorbar's plan bbox is only the bar; its tick numbers and label sit
    outside it.  Pad the relevant side so an auto page does not clip them.
    Text layers are map coordinates and normally inside the frame; they are
    deliberately ignored.  ``figure.title``/``subtitle`` are not map text:
    when ``reserve_title`` is true their height is added above the content so
    an auto page does not clip them.

    ``extent`` overrides the base frame box (a multi-panel grid is wider than
    one panel).  ``shared`` elements are laid out against the whole grid;
    ``panel: N`` elements are translated by that panel's origin, exactly as
    the generated script places them.
    """
    base = extent if extent is not None else (0.0, 0.0, fw, fh)
    boxes = [base]
    layout_w, layout_h = layout_extent(plan, fw, fh) or (None, None)
    panels = (plan.get("layout") or {}).get("panels") or {}
    rows, cols = panels.get("rows"), panels.get("cols")
    gap = panels.get("gap_cm", 0.0)
    if isinstance(gap, (int, float)):
        gx = gy = float(gap)
    else:
        gx, gy = float(gap[0]), float(gap[1])
    for el in plan.get("elements", []):
        if not el.get("on", True):
            continue
        if not (el.get("anchor") and el.get("size_cm")):
            continue
        ebw, ebh = (layout_w, layout_h) if (el.get("shared") and layout_w) \
            else (fw, fh)
        x0, y0, x1, y1 = element_bbox(el, ebw, ebh)
        idx = el.get("panel")
        if (not el.get("shared") and isinstance(idx, int)
                and isinstance(rows, int) and isinstance(cols, int)
                and 1 <= idx <= rows * cols):
            dx, dy = panel_offset(idx - 1, rows, cols, fw, fh, gx, gy)
            x0, y0, x1, y1 = x0 + dx, y0 + dy, x1 + dx, y1 + dy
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
    top = max(b[3] for b in boxes)
    if reserve_title:
        top += title_reserve_cm(plan)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), top)


def page_layout(plan, fw, fh, extent=None):
    """Return (PS_MEDIA, (xshift, yshift), (page_w, page_h), (content_w, content_h)).

    ``media="auto"`` makes the page exactly the frame+elements plus
    ``page_margin_cm`` on every side.  A fixed page (A4/letter) is kept but the
    figure is centred on it, so a plan that asks for A4 still looks composed.
    PyGMT's default one-inch page margin is bypassed by an explicit
    ``fig.shift_origin``; that also makes the lower-left page corner a known
    absolute origin for crop=False snapshots.

    ``extent`` is the full drawing footprint when it is not one frame (a
    multi-panel grid); element anchors still resolve against one panel unless
    they declare ``shared``.
    """
    fig = plan.get("figure", {})
    media = fig.get("media", "auto")
    margin = float(fig.get("page_margin_cm", 1.5))
    x0, y0, x1, y1 = content_bbox(plan, fw, fh, extent)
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


def layer_comments(layer, kind, base, out, indent=""):
    """Human-readable meaning of every plan field consumed by this layer."""
    reg = layer.get("region")
    proj = layer.get("projection")
    if reg is not None or proj is not None:
        out.append(f"{indent}# overrides: region={reg!r} (lon/lat box), "
                   f"projection={proj!r} (GMT -J); absent = map default")
    if kind == "grdimage":
        out.append(f"{indent}# grid={_data_path(layer['grid'], base)!r}: input grid")
        out.append(f"{indent}# cmap={layer.get('cmap', 'geo')!r}: CPT name; "
                   "the matching CPT block is written below")
        if layer.get("shading"):
            out.append(f"{indent}# shading={layer['shading']!r}: GMT -I illumination")
    elif kind == "coast":
        for key in ("shorelines", "water", "land", "borders"):
            if layer.get(key) is not None:
                out.append(f"{indent}# {key}={layer[key]!r}: GMT -W/-S/-G/-N "
                           "(pen/fill; None = GMT default)")
        if layer.get("resolution"):
            out.append(f"{indent}# resolution={layer['resolution']!r}: GMT -D "
                       "coastline resolution")
        if layer.get("area_thresh") is not None:
            out.append(f"{indent}# area_thresh={layer['area_thresh']!r}: GMT -A "
                       "minimum feature area (km^2)")
    elif kind == "plot":
        out.append(f"{indent}# data={_data_path(layer['data'], base)!r}: "
                   "GMT table (segments start with '>')")
        for key, flag in (("fill", "-G polygon/point fill"), ("pen", "-W outline pen"),
                          ("style", "-S symbol/style; absent = line")):
            if layer.get(key) is not None:
                out.append(f"{indent}# {key}={layer[key]!r}: {flag}")
    elif kind == "meca":
        out.append(f"{indent}# event/spec={layer.get('event', layer.get('spec'))!r}: "
                   "focal mechanism (strike/dip/rake/magnitude/lon/lat/depth)")
        out.append(f"{indent}# scale={layer.get('scale', '1c')!r}: beachball size")
        for key in ("convention", "component", "compression_fill",
                    "extension_fill", "pen", "outline", "nodal"):
            if layer.get(key) is not None:
                out.append(f"{indent}# {key}={layer[key]!r}: PyGMT meca option")
    elif kind == "histogram":
        out.append(f"{indent}# data={_data_path(layer['data'], base)!r}: input table")
        for key in ("series", "histtype", "fill", "pen", "bar_width",
                    "bar_offset", "center", "horizontal", "cumulative",
                    "distribution", "stairs", "annotate"):
            if layer.get(key) is not None:
                out.append(f"{indent}# {key}={layer[key]!r}: PyGMT histogram option")
    elif kind == "text":
        out.append(f"{indent}# x={layer.get('x')!r}, y={layer.get('y')!r}: "
                   "text anchor in map coordinates")
        out.append(f"{indent}# text={layer.get('text')!r}: drawn string")
        out.append(f"{indent}# font={layer.get('font', '8p,Helvetica,black')!r}: "
                   "size,family,color")
        out.append(f"{indent}# justify={layer.get('justify', 'CM')!r}: GMT two-letter "
                   "alignment")
    elif kind == "frame":
        out.append(f"{indent}# frame={layer.get('frame')!r}: GMT -B axes/tick labels")
    elif kind in {"grdview", "plot3d"}:
        out.append(f"{indent}# perspective={layer.get('perspective')!r}, "
                   f"zsize={layer.get('zsize')!r}: 3D viewpoint and vertical axis")
        if layer.get("zrange"):
            out.append(f"{indent}# zrange={layer['zrange']!r}: appended to a "
                       "4-element region to make a 6-element 3D region")
    elif kind == "subplot":
        out.append(f"{indent}# {layer.get('nrows')}x{layer.get('ncols')} panels, "
                   "row-major from the top-left; each panel gets its own frame "
                   "and snapshot")


def emit_layer(layer, region, projection, out, indent="", base=None, workdir=None,
               oblique=None):
    """Emit one layer (and its CPT if needed) as PyGMT source lines.

    ``oblique`` (set by build_script for Oa projections) selects the native
    ``-R...+r`` frame (mode ``native``) or the projected-X resampling fallback
    (mode ``resample``).  The fallback only supports grid/frame/raw layers.
    """
    base = pathlib.Path(base or ".")
    kind = layer["type"]
    if oblique is not None:
        reg = oblique["region"]
        proj = oblique["projection"]
    else:
        reg = layer.get("region", region)
        proj = layer.get("projection", projection)
    lid = layer.get("id", kind)
    if kind not in {"raw", "categorical"}:
        out.append(f"{indent}# --- layer {lid} ({kind})")
        layer_comments(layer, kind, base, out, indent)
    if (oblique is not None and oblique.get("mode") != "native"
            and kind not in {"grdimage", "frame", "raw"}):
        raise ValueError(
            f"oblique layer {lid!r} ({kind}) is not supported by the "
            "resampling fallback: only grdimage/frame/raw can be resampled. "
            "Use the native oblique mode (default) or a template.")
    if kind == "grdimage":
        cpt_lines, cpt_expr = emit_cpt(layer.get("cmap", "geo"), lid, out, indent)
        out.extend(cpt_lines)
        if oblique is not None and oblique.get("mode") == "native":
            # Native oblique rectangle: GMT samples the geographic grid over
            # the whole frame, including corners outside the nominal lat/lon
            # box (the grid normally extends farther).  No resampling.
            args = [f"grid={_data_path(layer['grid'], base)!r}",
                    f"region={reg!r}", f"projection={proj!r}",
                    f"cmap={cpt_expr}"]
        elif oblique is not None:
            src = _data_path(layer["grid"], base)
            # Name by source grid so stacked panels do not overwrite each
            # other's resampled file (panel inner layers often share the id).
            dst_name = f"{pathlib.Path(str(layer['grid'])).stem}_oblique.nc"
            out.append(f"{indent}# oblique: resample the geographic grid onto "
                       "the map plane so the frame stays rectangular")
            out.append(f"{indent}grid = oblique_grid({src!r}, "
                       f"str(OUT / {dst_name!r}))")
            args = [f"grid=grid", f"region={reg!r}", f"projection={proj!r}",
                    f"cmap={cpt_expr}"]
        else:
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
    elif kind == "categorical":
        # OGR/GMT polygons coloured by one attribute through an external CPT.
        # GMT reads @D and @H natively, so the default route hands the original
        # file straight to fig.plot: holes stay holes and no per-ring copy can
        # shift attributes or destroy topology.  Python conversion remains an
        # explicit fallback for options that need a rewritten colour table.
        data = _data_path(layer["data"], base)
        cpt = _data_path(layer["cpt"], base)
        data_abs = _abs_path(layer["data"], base)
        cpt_abs = _abs_path(layer["cpt"], base)
        field = layer.get("category_field", ogr_gmt.DEFAULT_FIELD)
        mode = layer.get("render", "native")
        if mode not in {"native", "preprocess"}:
            raise ValueError(
                f"categorical layer {lid!r}: render must be 'native' or "
                f"'preprocess', got {mode!r}")
        aliases = layer.get("cpt_aliases") or {}
        info = ogr_gmt.audit(data_abs, cpt_abs, field, aliases)
        if info["rings_without_attrs"] or info["rings_with_empty_field"]:
            raise ValueError(
                f"categorical layer {lid!r}: {info['rings_without_attrs']} ring(s) "
                f"without @D attrs, {info['rings_with_empty_field']} with empty "
                f"{field!r}; first lines {info['first_missing_lines']}"
                f"{info['first_empty_lines']}")
        fallback_keys = []
        if aliases:
            fallback_keys.append("cpt_aliases")
        if "missing_colour" in layer:
            fallback_keys.append("missing_colour")
        if layer.get("strict_categories"):
            fallback_keys.append("strict_categories")
        if mode == "native" and fallback_keys:
            raise ValueError(
                f"categorical layer {lid!r}: {fallback_keys} only apply to "
                "Python preprocessing; set \"render\": \"preprocess\" "
                "explicitly or remove them")

        out.append(f"{indent}# --- layer {lid} (categorical: {field} -> CPT)")
        out.append(f"{indent}# input: {data}")
        out.append(f"{indent}# CPT: {cpt}")
        out.append(f"{indent}# categories (exact audit): "
                   f"{len(info['categories'])}; unresolved (exact audit): "
                   f"{len(info['unresolved'])}")
        if mode == "native":
            out.append(f"{indent}# native OGR/GMT: GMT reads @D attributes and "
                       "hole rings directly; no converted polygon file")
            if info["unresolved"]:
                out.append(
                    f"{indent}# note: GMT category lookup may resolve a missing "
                    "exact key by CPT prefix; inspect the rendered colours")
            args = [f"data={data!r}", f"cmap={cpt!r}",
                    f"aspatial={'Z=' + field!r}", "fill='+z'"]
            if layer.get("pen") is not None:
                args.append(f"pen={layer['pen']!r}")
            args += [f"region={reg!r}", f"projection={proj!r}"]
            out.append(f"{indent}fig.plot({', '.join(args)})")
        else:
            if info["unresolved"] and layer.get("strict_categories"):
                raise ValueError(
                    f"categorical layer {lid!r}: categories missing from CPT "
                    f"{info['unresolved']} (use cpt_aliases or fix the CPT)")
            missing = tuple(layer.get("missing_colour", (200, 200, 200)))
            target_abs = (pathlib.Path(workdir or base) / "data" /
                          f"{lid}_categories.gmt").resolve()
            target_abs.parent.mkdir(parents=True, exist_ok=True)
            stats = ogr_gmt.write_category_gmt(data_abs, cpt_abs, target_abs,
                                               field, missing, aliases)
            target = _data_path(str(target_abs), base)
            out.append(f"{indent}# preprocess fallback: categories resolved in "
                       f"Python; rings coloured with fallback: "
                       f"{stats['missing_colour']}")
            if aliases:
                out.append(f"{indent}# cpt_aliases: {aliases}")
            out.append(f"{indent}# converted polygons (one > -G segment per "
                       f"ring): {target}")
            args = [f"data={target!r}"]
            if layer.get("pen") is not None:
                args.append(f"pen={layer['pen']!r}")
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
    elif kind in {"grdview", "plot3d"}:
        # 3D view.  perspective/zsize are usually inherited from map; the
        # footprint for page layout is still map.frame_cm (measure.py skips
        # G2/D1 for 3D and the visual check owns viewpoint/occlusion).
        camera = []
        for key in ("perspective", "zsize"):
            if layer.get(key) is not None:
                camera.append(f"{key}={layer[key]!r}")
        region3d = reg
        zrange = layer.get("zrange")
        if zrange and isinstance(reg, (list, tuple)) and len(reg) == 4:
            region3d = list(reg) + list(zrange)
        if kind == "grdview":
            cpt_lines, cpt_expr = emit_cpt(layer.get("cmap", "geo"), lid, out,
                                           indent)
            out.extend(cpt_lines)
            args = [f"grid={_data_path(layer['grid'], base)!r}",
                    f"region={region3d!r}", f"projection={proj!r}",
                    f"cmap={cpt_expr}"] + camera
            if layer.get("drape_grid"):
                args.append(f"drape_grid={_data_path(layer['drape_grid'], base)!r}")
            if layer.get("shading"):
                args.append(f"shading={layer['shading']!r}")
            if layer.get("surftype") is not None:
                args.append(f"surftype={layer['surftype']!r}")
            if layer.get("frame") is not None:
                args.append(f"frame={normalize_frame(layer['frame'])!r}")
            out.append(f"{indent}fig.grdview({', '.join(args)})")
        else:
            args = [f"data={_data_path(layer['data'], base)!r}",
                    f"region={region3d!r}", f"projection={proj!r}"] + camera
            for key in ("style", "fill", "pen", "cmap"):
                if layer.get(key) is not None:
                    args.append(f"{key}={layer[key]!r}")
            if layer.get("frame") is not None:
                args.append(f"frame={normalize_frame(layer['frame'])!r}")
            out.append(f"{indent}fig.plot3d({', '.join(args)})")
    elif kind == "subplot":
        raise ValueError(
            f"subplot layer {lid!r} must be handled by build_script (it "
            "shifts the origin per panel); it cannot be nested in an element")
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


def relation_for(a, relations):
    """The stacked relation that places element ``a`` (or None)."""
    for rel in relations or []:
        if rel.get("a") == a and rel.get("type", "stacked") == "stacked":
            return rel
    return None


def emit_element(el, region, projection, fw, fh, out, indent="", base=None,
                 relations=None, workdir=None, label_font=None):
    kind = el["type"]
    anchor = el["anchor"].upper() if el.get("anchor") else "-"
    # Only print the fields the element actually has: a panel label has no
    # size_cm, and "size None" in the generated header is just noise.
    desc = f"# --- element {el['id']} ({kind}"
    if anchor != "-":
        desc += f", anchor {anchor}"
    if el.get("offset_cm"):
        desc += f", offset {el['offset_cm']}"
    if el.get("size_cm"):
        desc += f", size {el['size_cm']}"
    out.append(f"{indent}{desc})")
    if el.get("anchor"):
        out.append(f"{indent}# anchor={anchor}: which corner/edge of this element "
                   "is pinned to the same corner/edge of the map frame")
    if el.get("offset_cm"):
        out.append(f"{indent}# offset_cm={el['offset_cm']!r}: shift from that frame "
                   "corner in cm; +x = right, +y = up")
    if el.get("size_cm"):
        out.append(f"{indent}# size_cm={el['size_cm']!r}: planned width/height in cm "
                   "(legend height is auto; the value is an estimate)")
    if kind == "colorbar":
        out.append(f"{indent}# cpt={el.get('cpt', 'geo')!r}: CPT; "
                   f"label={el.get('label')!r}: units; "
                   f"frame={el.get('frame', 'af')!r}: tick/label frame")
    elif kind == "legend":
        out.append(f"{indent}# box={el.get('box', True)!r}: white background + black "
                   "border; width comes from size_cm[0]")
        out.append(f"{indent}# items ({len(el.get('items', []))}): "
                   "symbol, size, fill, pen -> text")
        for i, it in enumerate(el.get("items", [])):
            out.append(f"{indent}#   [{i}] symbol={it.get('symbol', 'c')!r}, "
                       f"size={it.get('size_cm', 0.25)!r}cm, "
                       f"fill={it.get('fill', 'black')!r}, "
                       f"pen={it.get('pen', '0.5p')!r} -> {it.get('text')!r}")
    elif kind == "scalebar":
        out.append(f"{indent}# length={el.get('length', el.get('length_km'))!r}: "
                   "GMT -L length (e.g. '500k' = 500 km); "
                   f"fancy={el.get('fancy', True)!r}: alternate blocks; "
                   f"box={el.get('box', True)!r}; "
                   f"unit={el.get('unit', False)!r}: append +u to annotations; "
                   f"label={el.get('label', False)!r}: +l text, not the unit switch")
    elif kind == "northarrow":
        out.append(f"{indent}# fancy={el.get('fancy', 1)!r}: rose style; "
                   f"labels={el.get('labels', False)!r}: N/E/S/W text")
    elif kind == "inset":
        out.append(f"{indent}# region={el.get('region')!r}, "
                   f"projection={el.get('projection')!r}: inset map; "
                   f"layers={len(el.get('layers', []))} nested layer(s)")
    elif kind == "text":
        out.append(f"{indent}# x={el.get('x')!r}, y={el.get('y')!r}: map coords; "
                   f"text={el.get('text')!r}; font={el.get('font')!r}; "
                   f"font_pt={el.get('font_pt')!r} (used when font is omitted); "
                   f"justify={el.get('justify', 'CM')!r}")
    elif kind == "panel_label":
        out.append(f"{indent}# text={el.get('text')!r}: panel tag, e.g. '(a)'")
        out.append(f"{indent}# anchor+offset_cm: the text-corner lands on that "
                   "frame corner plus offset_cm (inward = +x/-y at a top corner)")
        out.append(f"{indent}# box={el.get('box', True)!r}: white box + black "
                   "outline; the box grows by clearance beyond the text corner")
        out.append(f"{indent}# font: element font/font_pt or figure.panel_label_pt "
                   f"({label_font or 'default'})")
    if kind == "colorbar":
        cpt_lines, cpt_expr = emit_cpt(el.get("cpt", "geo"), el["id"], out, indent)
        out.extend(cpt_lines)
        cbar_frame = el.get("frame")
        if not cbar_frame and el.get("label"):
            cbar_frame = f"af+l{el['label']}"
        out.append(
            f"{indent}fig.colorbar(cmap={cpt_expr}, "
            f"position={colorbar_position(el, fw, fh)!r}, "
            f"frame={cbar_frame or 'af'!r}, "
            f"H=True{colorbar_triangle_kwargs(el)})"
            f"  # -H: keep plan font sizes (GMT>=6.5 auto-scales)")
    elif kind == "text":
        # `font` wins when both are given; `font_pt` is the shorthand for
        # "just this size, default family".  measure T1 reads both.
        if el.get("font"):
            font = el["font"]
        elif el.get("font_pt") is not None:
            font = f"{float(el['font_pt']):g}p"
        else:
            font = "8p,Helvetica,black"
        out.append(
            f"{indent}fig.text(x={el['x']!r}, y={el['y']!r}, text={el['text']!r}, "
            f"font={font!r}, "
            f"justify={el.get('justify', 'CM')!r}, "
            f"region={region!r}, projection={projection!r})")
    elif kind == "panel_label":
        # GMT's -F+c<anchor> places the *text* corner at the frame corner and
        # justifies the string to match, so the label grows into the map.  The
        # box (fill/pen/clearance) pads outwards from that corner; keep
        # offset_cm larger than the clearance to leave the outline inside.
        code = (el.get("anchor") or "TL").upper()
        dx, dy = (el.get("offset_cm") or [0.0, 0.0])[:2]
        # `font` wins; `font_pt` keeps the default family; otherwise the
        # figure-wide panel-label font (bold, panel_label_pt).
        font = el.get("font")
        if not font and el.get("font_pt") is not None:
            font = f"{float(el['font_pt']):g}p"
        font = font or label_font or "8p,Helvetica-Bold,black"
        call = [f"position={code!r}",
                f"offset=({_cm(dx)!r}, {_cm(dy)!r})",
                f"text={el['text']!r}", f"font={font!r}"]
        if el.get("box", True):
            call += [f"fill={el.get('fill', 'white')!r}",
                     f"pen={el.get('pen', '0.6p,black')!r}",
                     f"clearance={el.get('clearance', '0.15c/0.08c')!r}"]
        out.append(f"{indent}fig.text(" + ", ".join(call) + ")")
    elif kind == "legend":
        spec = legend_spec(el)
        rel = relation_for(el["id"], relations)
        if rel:
            side = rel.get("side", "above")
            default_align = "R" if side in ("above", "below") else "B"
            align = rel.get("align", default_align).upper()
            gap = rel.get("gap_cm", 0.0)
            if isinstance(gap, (list, tuple)):
                gap = gap[0]
            pos = (f"_stack_position({el['id']!r}, {rel['b']!r}, "
                   f"{side!r}, {align!r}, {float(gap):g})")
            out.append(
                f"{indent}# placed by relation {rel.get('id', '?')}: "
                f"{side} of {rel['b']}, align {align}, gap {float(gap):g}cm")
        else:
            pos = _pos_expr(el, fw, fh)
        out.append(
            f"{indent}fig.legend(spec=io.StringIO({spec!r}), "
            f"position={pos}, "
            f"width={_cm(el['size_cm'][0])!r}, box={el.get('box', True)!r})")
    elif kind == "scalebar":
        length = el.get("length", f"{_g(el['length_km'])}k")
        out.append(
            f"{indent}fig.scalebar(length={length!r}, "
            f"position={_pos_expr(el, fw, fh)}, "
            f"fancy={el.get('fancy', True)!r}, box={el.get('box', True)!r}, "
            f"label={el.get('label', False)!r}, "
            f"unit={el.get('unit', False)!r})")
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
            emit_layer(layer, el["region"], el["projection"], out, indent + "    ",
                       base, workdir)
    else:
        raise ValueError(f"unsupported element type: {kind}")


# --- script assembly -------------------------------------------------------

# Emitted only when plan.relations contains a stacked placement.  It measures
# the reference element's step PDF (drawings only, so shifted page text does
# not pollute the bbox) and returns a PyGMT Position.  Keeping this helper in
# the generated script means the user can see and edit the exact placement rule.
STACK_HELP = '''
# --- relation placement (generated from plan.relations) -------------------
# Each snap() is cumulative.  The drawings in step k minus step k-1 are
# exactly the element drawn by step k, so we can stack a legend on the actual
# bbox of an earlier legend instead of guessing its auto height.
def _step_drawings(pdf_path):
    import pymupdf
    page = pymupdf.open(pdf_path)[0]
    return {tuple(round(v, 1) for v in (d["rect"].x0, d["rect"].y0,
                                      d["rect"].x1, d["rect"].y1))
            for d in page.get_drawings()}


def _step_bbox(sid):
    idx = next(i for i, s in enumerate(manifest) if s["id"] == sid)
    new = _step_drawings(STEPS / manifest[idx]["file"])
    if idx:
        new -= _step_drawings(STEPS / manifest[idx - 1]["file"])
    if not new:
        raise RuntimeError(f"relation: step {sid!r} produced no drawings")
    xs0, ys0, xs1, ys1 = zip(*new)
    return min(xs0), min(ys0), max(xs1), max(ys1)


def _stack_position(a, b, side, align, gap):
    """Place a's aligned edge ``gap`` cm from b's opposite edge.

    side  : above | below | left | right (a relative to b)
    align : L/C/R for above/below, B/M/T for left/right
    """
    bb = _step_bbox(b)
    # PDF points (top-left origin) -> plotcoords cm (frame lower-left, y up).
    x0 = bb[0] / 72 * 2.54 - FRAME_LL_CM[0]
    x1 = bb[2] / 72 * 2.54 - FRAME_LL_CM[0]
    y0 = (PAGE_H_CM - bb[3] / 72 * 2.54) - FRAME_LL_CM[1]
    y1 = (PAGE_H_CM - bb[1] / 72 * 2.54) - FRAME_LL_CM[1]
    if side in ("above", "below"):
        ax = {"L": x0, "C": (x0 + x1) / 2, "R": x1}[align]
        if side == "above":
            ref = (ax, y1 + gap)
            anchor = {"L": "BL", "C": "BC", "R": "BR"}[align]
        else:
            ref = (ax, y0 - gap)
            anchor = {"L": "TL", "C": "TC", "R": "TR"}[align]
    else:
        ay = {"B": y0, "M": (y0 + y1) / 2, "T": y1}[align]
        if side == "left":
            ref = (x0 - gap, ay)
            anchor = {"B": "BR", "M": "MR", "T": "TR"}[align]
        else:
            ref = (x1 + gap, ay)
            anchor = {"B": "BL", "M": "ML", "T": "TL"}[align]
    print(f"relation: {a} {side} {b}: gap {gap:g}cm, align {align}")
    return Position(refpoint=ref, cstype="plotcoords", anchor=anchor)

'''

HEADER = '''#!/usr/bin/env python3
"""Generated by gmt_plot-plot/scripts/render_figure.py from plan.json.

plan     : {plan_path}
figure   : {final_path}
snapshots: {steps_dir}/NN_<id>.pdf
step mode: {steps_mode}
previews : {preview_dir}/contact.png + lowres/final.png (via preview.py)

This is the deliverable script: plain PyGMT, meant to be edited.  Keep
experiments under build/proto/ by passing --script build/proto/<name>.py;
re-running render_figure.py without --script overwrites build/plot.py.
After editing, run measure.py against manifest.json to see how far the
figure has drifted from plan.json, and preview.py on the same manifest to
see which step changed.
"""
import io
import json
import os
import pathlib
import sys

import pygmt
from pygmt.params import Position

OUT = {out_expr}
STEPS = OUT / "steps"
CPT = OUT / "cpt"
STEPS.mkdir(parents=True, exist_ok=True)
CPT.mkdir(parents=True, exist_ok=True)
for _stale in STEPS.glob("*.pdf"):
    _stale.unlink()                     # manifest describes this run only
# Plan directory, derived from this script's location (not a baked absolute
# path), so the whole workspace can be copied/moved and still rerun.
BASE = (pathlib.Path(__file__).resolve().parent / {base_rel!r}).resolve()
os.chdir(BASE)                      # runnable from any cwd; keeps GMT inputs short
PLAN = BASE / {plan_name!r}          # provenance string only; never read
PAGE_CM = {page_cm!r}
PAGE_H_CM = {page_h_cm!r}
FRAME_LL_CM = {frame_ll_cm!r}   # frame lower-left in page cm

pygmt.config(
{config_lines}
)

if os.environ.get("GMT_PLOT_AUDIT") == "1":
    pygmt.config(GMT_VERBOSE="d")

# Coordinate conventions used below
#   * Position(refpoint=(x, y), cstype="plotcoords"): cm from the frame's
#     lower-left corner, y up.  This is the plan's anchor point.
#   * colorbar position "x<x0>c/<y0>c+jBL+w<length>c/<thickness>c": the bar's
#     lower-left corner; +h makes it horizontal; +mal moves annotations to
#     the other side (left of a vertical bar / above a horizontal one).
#   * each snap() is cumulative: step k minus step k-1 is exactly what step k
#     drew, which is how measure.py attributes defects to an element.  Compact
#     mode keeps the frame checkpoint plus every element, so element diffs stay
#     isolated without exporting every intermediate data layer.
#   * the frame is drawn after the data layers so its annotations sit on top.
#
# Frame size from plan: {frame_cm}
# Page: {page_note}
# shift_origin below zeroes PyGMT's default one-inch page margin; the frame
# then sits at the planned offset inside a page of known absolute size.
'''

INIT = '''
fig = pygmt.Figure()
fig.shift_origin(xshift={xshift!r}, yshift={yshift!r})
manifest = []


def snap(idx, sid, kind):
    """Cumulative snapshot: step k minus k-1 is what step k drew."""
    name = f"{{idx:02d}}_{{sid}}.pdf"
    fig.savefig(STEPS / name, crop=False)
    manifest.append({{"index": idx, "id": sid, "kind": kind, "file": name}})
'''

# 3D figures are composed twice: a draft pass measures the actual ink bbox of
# the perspective view, then the final pass is shifted so the view is centred
# (fixed media) or the page is sized to it (auto).  A flat frame footprint is
# a poor page-size predictor for a rotated box and its z axis.
GMT_CONFIG_KEY = re.compile(r"^[A-Z][A-Z0-9_]*$")


def figure_furniture(plan):
    """Validate and return (title, subtitle, gap_cm, gmt_config).

    ``figure.title``/``subtitle`` are page-level text; ``figure.gmt_config`` is
    a flat ``{PARAM: scalar}`` map emitted inside ``pygmt.config`` so an oblique
    frame can request e.g. ``MAP_ANNOT_OBLIQUE="lon_horizontal"`` without
    falling back to a hand-written script.  Unknown names are left to GMT
    (which reports them), but keys and values are type-checked here so a plan
    cannot inject source into the generated file.
    """
    fig = plan.get("figure") or {}
    title = fig.get("title")
    subtitle = fig.get("subtitle")
    for key, value in (("title", title), ("subtitle", subtitle)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"figure.{key} must be a non-empty string")
    gap = fig.get("title_gap_cm", 0.35)
    if not isinstance(gap, (int, float)) or float(gap) < 0:
        raise ValueError("figure.title_gap_cm must be a non-negative number")
    raw = fig.get("gmt_config")
    cfg = {}
    if raw is not None:
        if not isinstance(raw, dict):
            raise ValueError("figure.gmt_config must be an object")
        for key, value in raw.items():
            if not isinstance(key, str) or not GMT_CONFIG_KEY.match(key):
                raise ValueError(
                    f"figure.gmt_config key {key!r} must look like GMT_PARAM")
            if key == "PS_MEDIA":
                raise ValueError(
                    "figure.gmt_config cannot set PS_MEDIA; page size comes "
                    "from figure.media + page_margin_cm")
            if not isinstance(value, (str, int, float, bool)):
                raise ValueError(
                    f"figure.gmt_config[{key!r}] must be a string/number/bool")
            cfg[key] = value
    return title, subtitle, float(gap), cfg


def build_script(plan, outdir, final_name, plan_path, script_path,
                 steps_mode="compact"):
    """plan -> standalone PyGMT source (the only render path)."""
    if steps_mode not in {"compact", "full"}:
        raise ValueError("steps_mode must be 'compact' or 'full'")
    outdir = pathlib.Path(outdir)
    final = outdir / final_name
    script_dir = pathlib.Path(script_path).resolve().parent
    out_abs = outdir.resolve()
    try:
        out_rel = os.path.relpath(out_abs, script_dir)
        out_expr = (f"(pathlib.Path(__file__).resolve().parent / "
                    f"{out_rel!r}).resolve()")
    except ValueError:
        out_expr = f"pathlib.Path({str(out_abs)!r})"

    base = plan["figure"].get("base_font_pt", 8)
    title = plan["figure"].get("title_pt", round(base * 1.25, 1))
    panel = plan["figure"].get("panel_label_pt", round(base * 1.3, 1))
    family = plan["figure"].get("cjk_font") or "Helvetica"
    _fig_title, _fig_subtitle, title_gap, gmt_config = figure_furniture(plan)
    # panel_label elements share figure.panel_label_pt (preflight R11 asks for
    # >= 1.3x body text); panel_label_bold=False drops the Bold style.
    bold = "" if plan["figure"].get("panel_label_bold", True) is False else "-Bold"
    label_font = f"{float(panel):g}p,{family}{bold},black"
    # 3D is detected before frame_cm because perspective views may omit the
    # flat frame footprint entirely (preflight allows perspective OR frame_cm).
    is_3d = bool(plan["map"].get("perspective")) or any(
        l.get("type") in {"grdview", "plot3d"} for l in plan.get("layers", []))
    raw_frame = plan["map"].get("frame_cm")
    if (isinstance(raw_frame, (list, tuple)) and len(raw_frame) == 2
            and all(isinstance(v, (int, float)) for v in raw_frame)):
        fw, fh = float(raw_frame[0]), float(raw_frame[1])
    elif is_3d:
        fw, fh = projection_footprint(plan["map"].get("projection"))
    else:
        raise ValueError("map.frame_cm is required for 2D plans")
    region = plan["map"]["region"]
    projection = plan["map"]["projection"]
    is_oblique = (bool(plan["map"].get("oblique"))
                  or bool(OBLIQUE_RE.match(str(projection))))
    oblique = None
    if is_oblique and is_3d:
        raise ValueError("oblique Mercator and 3D perspective cannot be "
                         "combined in one plan")
    if is_oblique:
        mode = str(plan["map"].get("oblique_mode", "native")).lower()
        if mode not in {"native", "resample"}:
            raise ValueError("map.oblique_mode must be 'native' or 'resample'")
        # Native +r is the delivered form: it fills the rectangle with real
        # data, matching the GMT gallery/reference figures.  Resampling clips
        # to the nominal lon/lat box and leaves white corner triangles, so it
        # is a fallback, not an alternative style.  Honour an explicit
        # "resample" only when native cannot match frame_cm.
        native = oblique_native_frame(region, projection, fw, fh)
        if mode == "resample" and native is not None:
            print("WARN map.oblique_mode='resample' ignored: native -R...+r "
                  f"matches {fw:g} x {fh:g} cm at azimuth "
                  f"{native['azimuth']:.2f}; resampling is fallback-only.",
                  file=sys.stderr)
        elif native is None:
            print("WARN native oblique frame cannot match "
                  f"{fw:g} x {fh:g} cm near the requested azimuth; "
                  "falling back to resampling.", file=sys.stderr)
        geo = _region_4(region)
        geo_region = "/".join(f"{v:g}" for v in geo)
        if native is not None:
            draw_region = native["region"]
            draw_projection = native["projection"]
            oblique = {"mode": "native",
                       "region": draw_region, "projection": draw_projection,
                       "geo_region": geo_region,
                       "source_projection": projection,
                       "bbox": (0.0, fw, 0.0, fh), "flip": (1.0, 1.0),
                       "graticule": None, "nx": None,
                       "azimuth": native["azimuth"]}
        else:
            bbox, flip = oblique_frame(region, projection)
            x0, x1, y0, y1 = bbox
            aspect_h = fw * (y1 - y0) / (x1 - x0)
            if abs(fh - aspect_h) > 0.02 * aspect_h:
                print(f"WARN oblique frame_cm height {fh:g} cm does not match "
                      f"the projected aspect ({aspect_h:.2f} cm); the X "
                      "projection will stretch the map.  Update "
                      "plan.map.frame_cm.", file=sys.stderr)
            draw_region = [round(x0, 4), round(x1, 4),
                           round(y0, 4), round(y1, 4)]
            draw_projection = f"X{fw:g}c/{fh:g}c"
            oblique = {"mode": "resample",
                       "region": draw_region, "projection": draw_projection,
                       "geo_region": geo_region,
                       "source_projection": projection,
                       "bbox": bbox, "flip": flip,
                       "graticule": oblique_graticule_spec(plan, region),
                       "nx": max(240, int(round(fw * 40)))}
    else:
        draw_region, draw_projection = region, projection
    map_frame = plan["map"].get("frame", ["af", "WSne"])
    if oblique and oblique.get("mode") == "native":
        map_frame = frame_with_graticule_labels(map_frame, plan)
    layout = plan.get("layout") or {}
    subplots = [l for l in plan.get("layers", [])
                if l.get("type") == "subplot"]
    if len(subplots) > 1:
        raise ValueError("only one subplot layer per plan is supported: "
                         f"found {len(subplots)}")
    subplot_layer = subplots[0] if subplots else None
    rows = cols = gx = gy = None
    extent = None
    if subplot_layer is not None:
        rows, cols, gx, gy = panel_grid(subplot_layer, layout)
        extent = (0.0, 0.0, cols * fw + (cols - 1) * gx,
                  rows * fh + (rows - 1) * gy)
    camera = {key: plan["map"].get(key) for key in ("perspective", "zsize")}
    for layer in plan.get("layers", []):
        if layer.get("type") in {"grdview", "plot3d"}:
            for key in ("perspective", "zsize"):
                if camera.get(key) is None and layer.get(key) is not None:
                    camera[key] = layer[key]
    if is_3d:
        # A perspective view extends past the flat frame footprint, mostly
        # up and to one side.  Pad the auto page symmetrically by the
        # vertical-axis length so the default output is not clipped; the
        # template route remains the way to compose a tightly cropped 3D
        # figure with draft-pass centring.
        pad = 1.5 + zsize_cm(camera.get("zsize"))
        bx0, by0, bx1, by1 = extent or (0.0, 0.0, fw, fh)
        extent = (bx0 - pad, by0 - pad, bx1 + pad, by1 + pad)
    media, (sx, sy), (pw, ph), (cw, ch) = page_layout(plan, fw, fh, extent)
    relations = plan.get("relations") or []
    needs_stack = any(
        rel.get("type", "stacked") == "stacked"
        and any(el.get("id") == rel.get("a") and el.get("type") == "legend"
                for el in plan.get("elements", []))
        for rel in relations)
    cfg = [
        ("PS_MEDIA", media, "page: auto = content + 2*page_margin"),
        ("MAP_FRAME_TYPE", "plain",
         "GMT 6.7 defaults to fancy (checkerboard)"),
        ("FONT_ANNOT_PRIMARY", f"{base}p,{family},black", "tick annotations"),
        ("FONT_LABEL", f"{base}p,{family},black", "axis labels"),
        ("FONT_TITLE", f"{title}p,{family}-Bold,black", "map title"),
        ("FONT_HEADING", f"{panel}p,{family}-Bold,black",
         "panel/inset headings"),
    ]
    if oblique:
        cfg.append(("COLOR_NAN", "white",
                    "masked oblique corners -> page white"))
        # Hotine Oblique Mercator labels otherwise follow the oblique axis;
        # the reference figures keep longitudes horizontal.  A plan can
        # override this through figure.gmt_config.
        cfg.append(("MAP_ANNOT_OBLIQUE", "lon_horizontal",
                    "native oblique: keep longitude labels horizontal"))
        # Horizontal longitude labels at the lower corners otherwise touch
        # the latitude annotation; 0.22 cm is the value the reference figure
        # uses.  A plan can override it through figure.gmt_config.
        cfg.append(("MAP_ANNOT_OFFSET_PRIMARY", "0.22c",
                    "native oblique: keep corner annotations apart"))
    cfg_map = {key: value for key, value, _note in cfg}
    cfg_map.update(gmt_config)
    notes = {key: note for key, _value, note in cfg if key not in gmt_config}
    cfg = [f"    {key}={value!r}," + (f"  # {notes[key]}" if notes.get(key) else "")
           for key, value in cfg_map.items()]

    # Page-level shared title/subtitle.  Drawn after the page shift and before
    # any panel so its coordinates are the content origin; an oblique frame or
    # a subplot then needs no fake map-coordinate text layer for it.
    title_lines = figure_title_lines(plan)
    title_body = []
    idx = 0
    if title_lines:
        base_bbox = content_bbox(plan, fw, fh, extent, reserve_title=False)
        bx0, by0, bx1, by1 = extent or (0.0, 0.0, fw, fh)
        top = base_bbox[3]
        width, height = bx1 - bx0, top - by0
        region = [round(bx0, 4), round(bx1, 4), round(by0, 4), round(top, 4)]
        projection = f"X{width:g}c/{height:g}c"
        x = (bx0 + bx1) / 2
        y = top + title_gap
        title_body = ["# ============================================ figure title", ""]
        for line in title_lines:
            style = "-Bold" if line["kind"] == "title" else ""
            font = f"{line['font_pt']:g}p,{family}{style},black"
            title_body.append(
                f"fig.text(x={x:g}, y={y:g}, text={line['text']!r}, "
                f"font={font!r}, justify='BC', region={region!r}, "
                f"projection={projection!r}, no_clip=True)")
            y += line["font_pt"] * PT_TO_LINE_CM
        if steps_mode == "full":
            idx += 1
            title_body.append(f"snap({idx}, 'figure_title', 'title')")
            title_body.append("")
    body = title_body + ["", "# ================================================== layers", ""]

    def emit_shift(x, y, back=False):
        if back:
            x, y = -x, -y
        if x or y:
            body.append(f"fig.shift_origin(xshift={_cm(x)!r}, "
                        f"yshift={_cm(y)!r})")

    for layer in plan.get("layers", []):
        if layer.get("type") == "subplot":
            # Manual page-origin placement, not GMT subplot mode: each panel
            # is an independent map with its own frame.  Full mode snapshots
            # every panel; compact mode adds one layout checkpoint later.
            lid = layer.get("id", "subplot")
            for i, panel in enumerate(layer.get("panels") or []):
                if not isinstance(panel, dict):
                    raise ValueError(f"subplot layer {lid!r} panel {i} "
                                     "must be an object")
                pid = str(panel.get("id", i + 1))
                inner = panel.get("layer")
                if not isinstance(inner, dict):
                    raise ValueError(f"subplot layer {lid!r} panel {pid!r} "
                                     "needs a 'layer' object")
                inner = dict(inner)
                inner.setdefault("region", draw_region)
                inner.setdefault("projection", draw_projection)
                x, y = panel_offset(i, rows, cols, fw, fh, gx, gy)
                emit_shift(x, y)
                emit_layer(inner, draw_region, draw_projection, body,
                           base=plan_path.parent, workdir=outdir,
                           oblique=oblique)
                # Oblique frames are in projected coordinates, so automatic
                # lon/lat annotations would be wrong; draw the frame plain and
                # add the projected graticule + edge labels ourselves.
                if oblique and oblique.get("mode") != "native":
                    frame = ["wsne"]
                else:
                    frame = normalize_frame(map_frame)
                body.append(
                    f"fig.basemap(region={inner['region']!r}, "
                    f"projection={inner['projection']!r}, frame={frame!r})")
                if (oblique and oblique.get("mode") != "native"
                        and oblique["graticule"]):
                    body.append(
                        f"oblique_graticule(fig, {fw:g}, {fh:g})")
                if steps_mode == "full":
                    idx += 1
                    body.append(
                        f"snap({idx}, {lid + '_' + pid!r}, 'subplot')")
                emit_shift(x, y, back=True)
                body.append("")
            continue

        layer = dict(layer)
        if layer["type"] in {"grdview", "plot3d"}:
            is_3d = True
            for key in ("perspective", "zsize"):
                if layer.get(key) is None and camera.get(key) is not None:
                    layer[key] = camera[key]
                elif layer.get(key) is not None and camera.get(key) is None:
                    camera[key] = layer[key]
        emit_layer(layer, draw_region, draw_projection, body,
                   base=plan_path.parent, workdir=outdir, oblique=oblique)
        # A compact run keeps raw layers because G7 has no structured
        # geometry fallback; ordinary data layers fold into the frame step.
        if steps_mode == "full" or layer["type"] == "raw":
            idx += 1
            body.append(f"snap({idx}, {layer.get('id', layer['type'])!r}, "
                        f"{layer['type']!r})")
        body.append("")

    body += ["# frame last among structure so annotations sit on top of the data",
             ""]
    if subplot_layer is None:
        if is_3d:
            if camera.get("perspective") is None:
                raise ValueError("3D layers need map.perspective "
                                 "(or layer.perspective)")
            region3d = region
            zrange = plan["map"].get("zrange")
            if zrange and isinstance(region, (list, tuple)) and len(region) == 4:
                region3d = list(region) + list(zrange)
            frame = normalize_frame(plan["map"].get("frame", ["af", "WSneZ"]))
            args = [f"region={region3d!r}", f"projection={projection!r}",
                    f"frame={frame!r}",
                    f"perspective={camera['perspective']!r}"]
            if camera.get("zsize") is not None:
                args.append(f"zsize={camera['zsize']!r}")
            body.append(f"fig.basemap({', '.join(args)})")
        else:
            frame = (["wsne"] if oblique and oblique.get("mode") != "native"
                     else map_frame)
            emit_layer({"type": "frame", "region": draw_region,
                        "projection": draw_projection,
                        "frame": frame},
                       draw_region, draw_projection, body,
                       base=plan_path.parent, oblique=oblique)
            if (oblique and oblique.get("mode") != "native"
                    and oblique["graticule"]):
                body.append(f"oblique_graticule(fig, {fw:g}, {fh:g})")
        idx += 1
        body.append(f"snap({idx}, 'frame', 'frame')")
    elif steps_mode == "compact":
        # Subplots have no single drawn frame.  This cumulative checkpoint is
        # their data+frame state and the D1 reference; panels remain checked
        # on the final PDF by G2.
        idx += 1
        body.append(f"snap({idx}, 'layout', 'frame')")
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
        if oblique and el["type"] in {"text", "scalebar", "inset"}:
            raise ValueError(
                f"oblique element {el['id']!r} ({el['type']}) needs map "
                "coordinates or a map distance; project it by hand or move "
                "it to a template")
        efw, efh, dx, dy = fw, fh, 0.0, 0.0
        if subplot_layer is not None:
            if el.get("shared"):
                efw, efh = extent[2], extent[3]
            elif isinstance(el.get("panel"), int) \
                    and 1 <= el["panel"] <= rows * cols:
                dx, dy = panel_offset(el["panel"] - 1, rows, cols,
                                      fw, fh, gx, gy)
        emit_shift(dx, dy)
        emit_element(el, draw_region, draw_projection, efw, efh, body,
                     base=plan_path.parent, relations=relations,
                     workdir=outdir, label_font=label_font)
        idx += 1
        body.append(f"snap({idx}, {el['id']!r}, {el['type']!r})")
        emit_shift(dx, dy, back=True)
        body.append("")

    page_value = ("None" if is_3d
                  else f"[round({pw:g}, 2), round({ph:g}, 2)]")
    # A perspective view has no rectangular frame for measure.py to anchor;
    # auto-page 3D is cropped to its ink so the deliverable is not 40%
    # whitespace.  Fixed media (A4/letter) stays uncropped.
    crop_final = is_3d and plan["figure"].get("media", "auto") == "auto"
    out_lines = [f"fig.savefig(OUT / {final_name!r}, crop={crop_final!r})",
                 ("# auto 3D: crop to ink; no rectangular frame to measure."
                  if crop_final else
                  "# crop=False keeps the page origin absolute; measure.py needs that."),
                 "(OUT / 'manifest.json').write_text(json.dumps(",
                 f"    {{'plan': str(PLAN), 'final': str(OUT / {final_name!r}),",
                 f"     'page_cm': {page_value},",
                 f"     'steps_mode': {steps_mode!r},",
                 "     'steps': manifest}, ensure_ascii=False, indent=2))",
                 ("if os.environ.get('GMT_PLOT_AUDIT') == '1':\n"
                  "    pygmt.config(GMT_VERBOSE='warning')"),
                 f"print('rendered', len(manifest), 'steps ->', OUT / {final_name!r})",
                 ""]

    page_note = (f"{plan['figure'].get('media', 'auto')} {pw:.2f} x {ph:.2f} cm "
                 f"(content {cw:.2f} x {ch:.2f} cm, "
                 f"margin {plan['figure'].get('page_margin_cm', 1.5):g} cm)")
    base_rel = os.path.relpath(
        pathlib.Path(plan_path).resolve().parent,
        pathlib.Path(script_path).resolve().parent)
    header = HEADER.format(plan_path=str(pathlib.Path(plan_path).resolve()),
                           base_rel=base_rel,
                           plan_name=pathlib.Path(plan_path).name,
                           final_path=str(final.resolve()),
                           steps_dir=str(outdir.resolve() / "steps"),
                           preview_dir=str(outdir.resolve() / "preview"),
                           steps_mode=steps_mode,
                           out_expr=out_expr,
                           config_lines="\n".join(cfg),
                           frame_cm=f"{fw:g} x {fh:g} cm",
                           page_cm=[round(pw, 2), round(ph, 2)],
                           page_h_cm=round(ph, 3),
                           frame_ll_cm=(round(sx, 3), round(sy, 3)),
                           page_note=page_note,
                           xshift=f"{sx:.3f}c", yshift=f"{sy:.3f}c")
    helpers = STACK_HELP if needs_stack else ""
    if oblique and oblique.get("mode") == "resample":
        helpers += OBLIQUE_HELP.format(
            proj=oblique["source_projection"],
            geo_region=oblique["geo_region"],
            geo_bounds=tuple(round(v, 4) for v in _region_4(region)),
            bbox=tuple(round(v, 4) for v in oblique["bbox"]),
            flip=tuple(oblique["flip"]),
            graticule=oblique["graticule"],
            nx=oblique["nx"])
    init = INIT.format(xshift=f"{sx:.3f}c", yshift=f"{sy:.3f}c")
    return header + init + helpers + "\n".join(body + out_lines)


# --- entry point -----------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan", nargs="?")
    ap.add_argument("--outdir", default="build")
    ap.add_argument("--final", default="out.pdf")
    ap.add_argument("--script", default=None,
                    help="path of the generated script "
                         "(default: <outdir>/plot.py; use build/proto/<name>.py "
                         "for experiments)")
    ap.add_argument("--steps", choices=("compact", "full"), default="compact",
                    help="step PDF policy: compact (default) keeps the "
                         "frame/layout checkpoint, raw layers and every plan "
                         "element; full also exports every layer/panel/title")
    ap.add_argument("--check", action="store_true",
                    help="write the script but do not execute GMT")
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 if the plan has unknown/unsupported keys")
    ap.add_argument("--list-support", action="store_true",
                    help="print supported layer/element types and keys")
    ap.add_argument("--no-preview", action="store_true",
                    help="do not rasterise steps into <outdir>/preview/")
    ap.add_argument("--no-measure", action="store_true",
                    help="do not run measure.py immediately after rendering")
    ap.add_argument("--smoke", action="store_true",
                    help="run literal frame/CPT/legend smoke checks before render")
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

    script = pathlib.Path(args.script) if args.script else outdir / "plot.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    try:
        text = build_script(plan, outdir, args.final, plan_path, script,
                            steps_mode=args.steps)
    except ValueError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    script.write_text(text)

    checker = pathlib.Path(__file__).with_name("check_script.py")
    if checker.exists():
        cmd = [sys.executable, str(checker), str(script),
               "--plan", str(plan_path.resolve())]
        if args.smoke and not args.check:
            cmd.append("--smoke")
        check = subprocess.run(cmd, capture_output=True, text=True)
        print(check.stdout.strip() or "script check: no output")
        if check.returncode:
            if check.stderr.strip():
                print(check.stderr.strip(), file=sys.stderr)
            print("ERROR: generated script failed the pre-render checks",
                  file=sys.stderr)
            return 2
    else:
        print("WARN check_script.py missing; static script checks skipped",
              file=sys.stderr)

    if args.check:
        print(f"checked {script}: {len(problems)} warning(s), not executed")
        return 1 if (args.strict and problems) else 0

    if shutil.which("gs") is None:
        print("ERROR Ghostscript (gs) is not on PATH; PyGMT cannot write PDF/PNG "
              "without it.  Activate the GMT environment or install gs.",
              file=sys.stderr)
        return 2
    if shutil.which("gmt") is None:
        print("WARN gmt CLI is not on PATH; PyGMT will use its bundled library",
              file=sys.stderr)

    # Run the generated source itself, with the file name attached so any
    # traceback points at a real line the user can edit.  The script chdirs
    # to its BASE (plan directory); restore the caller's cwd afterwards so
    # later relative paths in this command still mean what they said.
    outdir_abs = outdir.resolve()
    script_abs = script.resolve()
    manifest_abs = outdir_abs / "manifest.json"
    old_cwd = pathlib.Path.cwd()
    code = compile(text, str(script_abs), "exec")
    log_path = outdir_abs / "render.log"
    log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    saved_stderr = os.dup(2)
    old_audit = os.environ.get("GMT_PLOT_AUDIT")
    os.environ["GMT_PLOT_AUDIT"] = "1"
    os.dup2(log_fd, 2)
    try:
        exec(code, {"__name__": "__main__", "__file__": str(script_abs)})
    except BaseException:
        traceback.print_exc()
        raise
    finally:
        sys.stderr.flush()
        os.dup2(saved_stderr, 2)
        os.close(saved_stderr)
        os.close(log_fd)
        if old_audit is None:
            os.environ.pop("GMT_PLOT_AUDIT", None)
        else:
            os.environ["GMT_PLOT_AUDIT"] = old_audit
        os.chdir(old_cwd)
    print(f"script: {script}")

    verify_scripts = (pathlib.Path(__file__).resolve().parents[2]
                      / "gmt_plot-verify" / "scripts")
    log_audit = verify_scripts / "log_audit.py"
    if log_audit.exists() and log_path.exists():
        audit_out = outdir_abs / "log_audit.json"
        r = subprocess.run(
            [sys.executable, str(log_audit), "--log", str(log_path),
             "--plan", str(plan_path.resolve()), "--out", str(audit_out)],
            capture_output=True, text=True)
        print(r.stdout.strip() or "log audit: no output")
        if r.returncode not in (0, 1):
            tail = (r.stderr.strip().splitlines() or ["unknown error"])[-1]
            print(f"log audit: skipped ({tail})", file=sys.stderr)

    domain_audit = verify_scripts / "data_domain.py"
    if domain_audit.exists():
        domain_out = outdir_abs / "domain_audit.json"
        r = subprocess.run(
            [sys.executable, str(domain_audit), "--plan",
             str(plan_path.resolve()), "--out", str(domain_out)],
            capture_output=True, text=True)
        print(r.stdout.strip() or "data domain: no output")
        if r.returncode:
            tail = (r.stderr.strip().splitlines() or ["unknown error"])[-1]
            print(f"data domain: skipped ({tail})", file=sys.stderr)

    if not args.no_preview:
        preview = pathlib.Path(__file__).with_name("preview.py")
        if preview.exists() and manifest_abs.exists():
            r = subprocess.run([sys.executable, str(preview),
                                "--manifest", str(manifest_abs)],
                               capture_output=True, text=True)
            if r.returncode == 0:
                print(r.stdout.strip() or "preview: ok")
            else:
                tail = (r.stderr.strip().splitlines() or ["unknown error"])[-1]
                print(f"preview: skipped ({tail})", file=sys.stderr)
        else:
            print("preview: skipped (preview.py or manifest.json missing)",
                  file=sys.stderr)

    # Immediate measurement: the first complete render is the moment to see
    # whether the plan was honoured, before any aesthetic polish.  Deferring
    # this to the end of the budget is how evaluation cases ran out of turns
    # with no defects.json at all.  A FAIL here does not abort the render;
    # it is the input to the polish loop.
    if not args.no_measure and manifest_abs.exists():
        measure = (pathlib.Path(__file__).resolve().parents[2]
                   / "gmt_plot-verify" / "scripts" / "measure.py")
        defects = outdir_abs / "defects.json"
        if measure.exists():
            r = subprocess.run(
                [sys.executable, str(measure), "--manifest", str(manifest_abs),
                 "--plan", str(plan_path.resolve()), "--out", str(defects)],
                capture_output=True, text=True)
            tail = (r.stdout.strip().splitlines() or [""])[-1]
            print(f"gate: {tail or 'measure produced no summary'}")
            if r.returncode not in (0, 1):
                err = (r.stderr.strip().splitlines() or ["unknown error"])[-1]
                print(f"gate: measure failed ({err}); defects.json may be stale",
                      file=sys.stderr)
            # Surface the actionable lines here.  semantic_audit keeps its
            # independence (it never imports this renderer); we only print
            # its findings so the first fix does not need another read.
            try:
                report = json.loads(defects.read_text())
            except Exception:  # noqa: BLE001 - stale/corrupt report
                report = {}
            entries = [e for e in (report.get("defects") or [])
                       if isinstance(e, dict)]
            semantic = [e for e in entries
                        if str(e.get("rule", "")).upper()
                        in {"G9", "G10", "G11", "G12", "G13"}]
            fails = [e for e in entries
                     if str(e.get("severity", "")).upper() == "FAIL"]
            if semantic:
                print(f"gate: semantic G9-G13: {len(semantic)} item(s)")
                for e in semantic[:4]:
                    print(f"  {e.get('severity')} {e.get('rule')} "
                          f"{e.get('element') or '-'}: {e.get('message')}")
            elif not fails:
                print("gate: semantic G9-G13 clean")
            for e in fails[:3]:
                print(f"gate: FAIL {e.get('rule')} "
                      f"{e.get('element') or '-'}: {e.get('message')}")
            print("gate: next = read defects.json (pdf_probe/log/data), then "
                  "inspect preview/lowres/final.png, close visual ids with "
                  "visual_inspect.py --approve, then rerun closeout.py --workdir .")
        else:
            print(f"gate: measure skipped ({measure} missing)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
