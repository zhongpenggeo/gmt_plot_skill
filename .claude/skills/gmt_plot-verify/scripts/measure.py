#!/usr/bin/env python3
"""Measure a rendered figure against plan.json, using step snapshots.

Inputs:  build/manifest.json + build/steps/*.pdf (from render_figure.py)
         build/preview/index.json (optional; adds a diff image to each defect)
Outputs: defects.json (step-level defects carry step/diff, relative to build/)
         + stdout summary

Identity: the k-th snapshot minus the (k-1)-th contains exactly what the k-th
snapshot call drew, so every new text span / image belongs to manifest[k]["id"].
Compact renders keep a frame/layout checkpoint plus every element (and raw
layer), so element-level geometry remains attributable without exporting every
intermediate data layer.  No image recognition, no guessing.

Checks (v0):
  G1  page size matches PS_MEDIA or manifest.page_cm (auto)
  G2  map frame size vs plan map.frame_cm; frames are matched as re/qu/paths or
      four split line edges (subplot panels); layout.panels checks count, size
      and row/column gaps; clipped frames fail.  3D (map.perspective) has no
      rectangular frame and skips G2/D1 with a WARN
  G3  colorbar bar bbox vs plan anchor/offset/size, delta in cm
  G4  legend/scalebar/northarrow/inset anchor corner vs plan (0.20 cm);
      panel_label text corner vs plan anchor/offset_cm (0.25 cm)
  G5  their sizes; auto-sized dimensions (legend height, scalebar length)
      are WARN only
  D1  text drawn on top of the densest 20% of an 8x8 ink grid (WARN)
  T1  text span font size vs figure.base_font_pt
  T2  text span pairwise overlap
  T3  legend internal layout: children inside the legend box, text/drawing and
      drawing/drawing overlap, row pitch >= swatch height (plan-independent)
  G6  declared element relations (stacked/aligned) checked on the step bboxes;
      acceptance items can reference a relation or a containment check

A plan is mandatory, including for hand-written/template figures: without
manifest.plan this exits 2.  ``--allow-no-plan`` is only for legacy artifacts,
and then just G1, T1 (base 8pt), T2 and T3 run.
"""
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import math
import pathlib
import re
import sys

import pymupdf

PT_CM = 28.3464567
MEDIA_PT = {"A4": (595, 842), "letter": (612, 792)}
TOL_CM = 0.20
# A panel tag is positioned by its text corner; GMT's line box and the glyph
# ink PyMuPDF reports differ by a few hundredths of a cm, so allow 0.25.
PANEL_LABEL_TOL_CM = 0.25
SHIFT_SLACK = 0.01          # pdf coords come back as floats; compare with slack


def _load_sibling(name):
    path = pathlib.Path(__file__).with_name(name + ".py")
    spec = importlib.util.spec_from_file_location(
        "gmt_plot_verify_" + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- extraction
def _quad_as_rect(item, tol=1.0):
    """Return the bbox of an axis-aligned PDF ``qu``, else None."""
    q = item[1]
    xs = [q.ul.x, q.ur.x, q.ll.x, q.lr.x]
    ys = [q.ul.y, q.ur.y, q.ll.y, q.lr.y]

    def unique(vals):
        out = []
        for v in sorted(vals):
            if not out or abs(v - out[-1]) > tol:
                out.append(v)
        return out

    if len(unique(xs)) != 2 or len(unique(ys)) != 2:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _overlap_ratio(a, b):
    dx = min(a[2], b[2]) - max(a[0], b[0])
    dy = min(a[3], b[3]) - max(a[1], b[1])
    if dx <= 0 or dy <= 0:
        return 0.0
    inter = dx * dy
    small = min((a[2] - a[0]) * (a[3] - a[1]),
                (b[2] - b[0]) * (b[3] - b[1]))
    return inter / small if small else 0.0


def _merge_near_rects(rects):
    """Collapse double-stroked frames but keep distinct rows/columns."""
    out = []
    for r in sorted(rects, key=lambda v: (v[2] - v[0]) * (v[3] - v[1])):
        if any(_overlap_ratio(r, o) > 0.80 for o in out):
            continue
        out.append(r)
    return out


def _line_frames(page, expected=None, min_side=40):
    """Rectangles assembled from four split line edges.

    GMT emits a subplot panel (and often a plain basemap) as many ``l``
    segments, one per tick interval, rather than one ``re``/``qu`` path.  The
    single-drawing matcher cannot see those; this one rebuilds candidate
    rectangles from horizontal/vertical segments and keeps the ones matching
    ``expected`` (cm) when given.
    """
    H, V = [], []
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] != "l":
                continue
            (x1, y1), (x2, y2) = (it[1].x, it[1].y), (it[2].x, it[2].y)
            if abs(y1 - y2) < 0.6 and abs(x1 - x2) > 0.08 * page.rect.width:
                H.append((y1, min(x1, x2), max(x1, x2)))
            elif abs(x1 - x2) < 0.6 and abs(y1 - y2) > 0.08 * page.rect.height:
                V.append((x1, min(y1, y2), max(y1, y2)))

    def cluster(vals):
        out = []
        for v in sorted(vals):
            if out and v - out[-1] <= 1.0:
                continue
            out.append(v)
        return out

    ys, xs = cluster([s[0] for s in H]), cluster([s[0] for s in V])

    def covered(intervals, a, b, tol=1.0):
        cur = a
        for s, e in sorted(intervals):
            if s > cur + tol:
                return False
            cur = max(cur, e)
            if cur >= b - tol:
                return True
        return cur >= b - tol

    def edge_h(y, x0, x1):
        return covered([(s[1], s[2]) for s in H if abs(y - s[0]) <= 1.0], x0, x1)

    def edge_v(x, y0, y1):
        return covered([(s[1], s[2]) for s in V if abs(x - s[0]) <= 1.0], y0, y1)

    ew = eh = tol = None
    if expected:
        ew, eh = float(expected[0]) * PT_CM, float(expected[1]) * PT_CM
        tol = (TOL_CM + 0.05) * PT_CM

    out = []
    for i in range(len(xs)):
        for k in range(i + 1, len(xs)):
            w = xs[k] - xs[i]
            if w < min_side or (ew is not None and abs(w - ew) > tol):
                continue
            for j in range(len(ys)):
                for m in range(j + 1, len(ys)):
                    h = ys[m] - ys[j]
                    if h < min_side or (eh is not None and abs(h - eh) > tol):
                        continue
                    x0, x1, y0, y1 = xs[i], xs[k], ys[j], ys[m]
                    if (edge_h(y0, x0, x1) and edge_h(y1, x0, x1)
                            and edge_v(x0, y0, y1) and edge_v(x1, y0, y1)):
                        out.append((x0, y0, x1, y1))
    return _merge_near_rects(out)


def _expected_frame_rects(page, expected, min_side=40):
    """All drawings whose bbox matches plan.map.frame_cm.

    A GMT frame can be emitted as ``re``, axis-aligned ``qu``, or a long path
    (Robinson/Mollweide).  Matching the planned size first is robust against
    insets, legends and layout boxes; it also lets a multi-panel figure return
    every panel frame instead of only the first one.
    """
    ew, eh = (float(expected[0]) * PT_CM, float(expected[1]) * PT_CM)
    tol = (TOL_CM + 0.05) * PT_CM
    found = []
    for d in page.get_drawings():
        r = d["rect"]
        if (min(r.width, r.height) >= min_side
                and abs(r.width - ew) <= tol and abs(r.height - eh) <= tol):
            found.append((r.x0, r.y0, r.x1, r.y1))
        for it in d["items"]:
            if it[0] == "re":
                rr = it[1]
                box = (rr.x0, rr.y0, rr.x1, rr.y1)
            elif it[0] == "qu":
                box = _quad_as_rect(it)
                if box is None:
                    continue
            else:
                continue
            if (abs((box[2] - box[0]) - ew) <= tol
                    and abs((box[3] - box[1]) - eh) <= tol):
                found.append(box)
    return sorted(_merge_near_rects(found), key=lambda r: (r[1], r[0]))


def frame_rect(page, min_side=40, expected=None):
    """Largest axis-aligned rectangle whose four edges exist as line segments."""
    if expected:
        matches = (_expected_frame_rects(page, expected, min_side)
                   + _line_frames(page, expected, min_side))
        if matches:
            matches = sorted(_merge_near_rects(matches),
                             key=lambda r: (r[1], r[0]))
            return matches[0]
    H, V, rects = [], [], []
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] == "re":
                r = it[1]
                rects.append((r.x0, r.y0, r.x1, r.y1))
                continue
            if it[0] == "qu":
                rect = _quad_as_rect(it)
                if rect is not None:
                    rects.append(rect)
                continue
            if it[0] != "l":
                continue
            (x1, y1), (x2, y2) = (it[1].x, it[1].y), (it[2].x, it[2].y)
            if abs(y1 - y2) < 0.6 and abs(x1 - x2) > 0.08 * page.rect.width:
                H.append((y1, min(x1, x2), max(x1, x2)))
            elif abs(x1 - x2) < 0.6 and abs(y1 - y2) > 0.08 * page.rect.height:
                V.append((x1, min(y1, y2), max(y1, y2)))

    def cluster(vals):
        out = []
        for v in sorted(vals):
            if out and v - out[-1] <= 1.0:
                continue
            out.append(v)
        return out

    ys, xs = cluster([s[0] for s in H]), cluster([s[0] for s in V])

    def covered(intervals, a, b, tol=1.0):
        """True if the union of (start, end) intervals covers [a, b].

        GMT splits a frame edge into one segment per tick/annotation interval
        (e.g. 72->188.7, 188.7->305.5), so requiring a single spanning segment
        made frame_rect miss perfectly straight frames and fall back to the
        largest filled polygon.
        """
        cur = a
        for s, e in sorted(intervals):
            if s > cur + tol:
                return False
            cur = max(cur, e)
            if cur >= b - tol:
                return True
        return cur >= b - tol

    def edge_h(y, x0, x1):
        return covered([(s[1], s[2]) for s in H if abs(y - s[0]) <= 1.0], x0, x1)

    def edge_v(x, y0, y1):
        return covered([(s[1], s[2]) for s in V if abs(x - s[0]) <= 1.0], y0, y1)

    candidates = list(rects)
    # All pairs, not just adjacent clusters: a double-line frame puts two
    # parallel edges ~3 pt apart, so the real left edge is never adjacent to
    # the real right edge in the sorted cluster list.
    for i in range(len(xs)):
        for k in range(i + 1, len(xs)):
            for j in range(len(ys)):
                for m in range(j + 1, len(ys)):
                    x0, x1, y0, y1 = xs[i], xs[k], ys[j], ys[m]
                    if min(x1 - x0, y1 - y0) < min_side:
                        continue
                    if (edge_h(y0, x0, x1) and edge_h(y1, x0, x1)
                            and edge_v(x0, y0, y1) and edge_v(x1, y0, y1)):
                        candidates.append((x0, y0, x1, y1))
    candidates = [r for r in candidates if min(r[2] - r[0], r[3] - r[1]) >= min_side]

    # A UTM frame follows the geographic edges of -R, so its top/bottom are
    # very slightly non-horizontal and the four-edge test misses it.  An inset
    # box is a true ``re`` and would otherwise win as the only candidate.
    # When the largest candidate is much smaller than the largest drawing on
    # the page, the latter is the map frame; use its bounding box.
    largest = None
    for d in page.get_drawings():
        r = d["rect"]
        if min(r.width, r.height) < min_side:
            continue
        if largest is None or r.width * r.height > largest.width * largest.height:
            largest = r
    if (candidates and largest is not None
            and max((r[2] - r[0]) * (r[3] - r[1]) for r in candidates)
            < 0.5 * largest.width * largest.height):
        return (largest.x0, largest.y0, largest.x1, largest.y1)

    if not candidates:
        # Curved / non-rectangular frames (Robinson, Mollweide, azimuthal, ...)
        # are emitted as one long path of short segments, so no four straight
        # edges exist.  That path's rect IS the plot bounding box, and it is
        # also the largest drawing on the page (the border encloses the data).
        best = None
        for d in page.get_drawings():
            r = d["rect"]
            if min(r.width, r.height) < min_side:
                continue
            if best is None or r.width * r.height > best.width * best.height:
                best = r
        if best is None:
            return None
        return (best.x0, best.y0, best.x1, best.y1)
    # Several -B invocations can stroke the frame twice, ~0.1 cm apart; both
    # rectangles then qualify.  The outer stroke is the one that grew, so
    # among near-equal candidates (within 5 % area) take the smallest -- that
    # is the line the projection actually maps to.
    candidates.sort(key=lambda r: (r[2] - r[0]) * (r[3] - r[1]), reverse=True)
    top = (candidates[0][2] - candidates[0][0]) * (candidates[0][3] - candidates[0][1])
    near = [r for r in candidates
            if (r[2] - r[0]) * (r[3] - r[1]) >= 0.95 * top]
    return min(near, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))


def frame_rects(page, min_side=40, expected=None):
    """Return every panel frame matching ``expected`` (top-to-bottom).

    Without an expected size, behave like :func:`frame_rect`: a single frame
    plus the legacy fallback for curved projections.
    """
    if expected:
        matches = (_expected_frame_rects(page, expected, min_side)
                   + _line_frames(page, expected, min_side))
        if matches:
            return sorted(_merge_near_rects(matches), key=lambda r: (r[1], r[0]))
    one = frame_rect(page, min_side=min_side)
    return [one] if one else []


def text_items(page):
    """Text spans keyed by (text, bbox).

    ``script`` marks a superscript/subscript run (e.g. the ``2`` in
    ``Coherency^2`` or the ``n`` in ``z_n``).  GMT renders those at ~70% of
    the parent font; they are a typesetting detail, not a separate type size,
    so T1 must not report them as a font-size defect.
    """
    out = {}
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            spans = line["spans"]
            max_size = max((s["size"] for s in spans), default=0.0)
            base = max(spans, key=lambda s: s["size"]) if spans else None
            for s in spans:
                bbox = tuple(round(v, 1) for v in s["bbox"])
                is_script = False
                if base is not None and len(spans) > 1 and max_size > 0:
                    if s["size"] < 0.80 * max_size:
                        # PDF y grows downwards: a raised glyph has a smaller
                        # origin.y than the baseline span, a lowered one larger.
                        dy = s["origin"][1] - base["origin"][1]
                        is_script = abs(dy) > 0.15 * max_size
                out[(s["text"], bbox)] = {
                    "text": s["text"], "bbox": bbox, "size": s["size"],
                    "script": is_script, "color": s.get("color"),
                }
    return out


def image_items(page):
    out = {}
    for im in page.get_image_info():
        bbox = tuple(round(v, 1) for v in im["bbox"])
        out[bbox] = {"bbox": bbox, "w": im.get("width"), "h": im.get("height")}
    return out


def drawing_items(page):
    """Vector drawings (rects/lines/paths) keyed by rounded bbox, for diffing."""
    out = {}
    for d in page.get_drawings():
        r = d["rect"]
        bbox = tuple(round(v, 1) for v in (r.x0, r.y0, r.x1, r.y1))
        out.setdefault(bbox, {"bbox": bbox, "items": len(d["items"])})
    return out


def ink_items(page):
    """Text, image, and vector bboxes that make up the visible content."""
    boxes = []
    boxes.extend(item["bbox"] for item in text_items(page).values())
    boxes.extend(item["bbox"] for item in image_items(page).values())
    boxes.extend(item["bbox"] for item in drawing_items(page).values())
    page_box = (0.0, 0.0, page.rect.width, page.rect.height)
    page_area = max(bbox_area(page_box), 1.0)
    return [box for box in boxes
            if bbox_area(box) > 0.1 and bbox_area(box) < 0.95 * page_area]


def page_ink_bbox(page):
    boxes = ink_items(page)
    return union_bbox(boxes) if boxes else None


def _sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def union_bbox(bboxes):
    return (min(b[0] for b in bboxes), min(b[1] for b in bboxes),
            max(b[2] for b in bboxes), max(b[3] for b in bboxes))


def to_frame_cm(bbox, fr):
    """PDF top-left bbox -> frame coordinates in cm (origin lower-left, y up)."""
    x0, y0, x1, y1 = bbox
    fx0, fy0, fx1, fy1 = fr
    return ((x0 - fx0) / PT_CM, (fy1 - y1) / PT_CM, (x1 - fx0) / PT_CM, (fy1 - y0) / PT_CM)


# ---------------------------------------------------------------- checks
class Defects:
    def __init__(self):
        self.items = []

    def add(self, sev, rule, element, message, expected=None, observed=None):
        self.items.append({"severity": sev, "rule": rule, "element": element,
                           "message": message, "expected": expected, "observed": observed})

    def fails(self):
        return [d for d in self.items if d["severity"] == "FAIL"]


def expected_bbox(el, fw, fh):
    anchor = el.get("anchor", "MC").upper()
    fx = {"L": 0.0, "C": 0.5, "R": 1.0}[anchor[1]]
    fy = {"T": 1.0, "M": 0.5, "B": 0.0}[anchor[0]]
    ew, eh = el["size_cm"]
    dx, dy = el.get("offset_cm", [0.0, 0.0])
    ax = {"L": 0.0, "C": fw / 2, "R": fw}[anchor[1]] + dx
    ay = {"B": 0.0, "M": fh / 2, "T": fh}[anchor[0]] + dy
    return (ax - fx * ew, ay - fy * eh, ax - fx * ew + ew, ay - fy * eh + eh)


def layout_frame(rects):
    """Bounding frame of all panels (PDF top-left coordinates)."""
    if not rects:
        return None
    return (min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects))


def _frame_cm(fr):
    return ((fr[2] - fr[0]) / PT_CM, (fr[3] - fr[1]) / PT_CM)


def _bbox_delta(el, fr, obs_bbox):
    """Largest coordinate error (cm) when ``obs_bbox`` is read in frame ``fr``."""
    if fr is None or obs_bbox is None:
        return float("inf")
    fw, fh = _frame_cm(fr)
    obs = to_frame_cm(obs_bbox, fr)
    exp = expected_bbox(el, fw, fh)
    return max(abs(obs[i] - exp[i]) for i in range(4))


def resolve_element_frame(el, rects, obs_bbox=None):
    """Return (frame, frame_w, frame_h, panel_index) for one plan element.

    Rules, in order:
      * ``shared: true`` -> the bounding frame of all panels (a bar/label that
        spans a 2x2 layout is not measured against one 7 cm panel);
      * ``panel: N`` -> the N-th panel, row-major (1-based);
      * no declaration -> the first panel, unless an observed bbox is given
        and another panel is clearly closer.  The fallback exists so a
        hand-written multi-panel script that forgot ``panel`` is not reported
        at a nonsensical position; the caller can still warn about ambiguity.
    """
    if not rects:
        return None, None, None, 0
    if el.get("shared"):
        fr = layout_frame(rects)
        fw, fh = _frame_cm(fr)
        return fr, fw, fh, 0
    declared = el.get("panel")
    if isinstance(declared, int) and 1 <= declared <= len(rects):
        fr = rects[declared - 1]
        fw, fh = _frame_cm(fr)
        return fr, fw, fh, declared
    if obs_bbox is not None and len(rects) > 1:
        scored = [(_bbox_delta(el, r, obs_bbox), i + 1, r)
                  for i, r in enumerate(rects)]
        delta, idx, fr = min(scored, key=lambda v: v[0])
        fw, fh = _frame_cm(fr)
        return fr, fw, fh, idx
    fr = rects[0]
    fw, fh = _frame_cm(fr)
    return fr, fw, fh, 1


def anchor_point(el, fw, fh):
    """The frame-cm point the element's anchor corner is supposed to reach."""
    anchor = el.get("anchor", "MC").upper()
    dx, dy = el.get("offset_cm", [0.0, 0.0])
    ax = {"L": 0.0, "C": fw / 2, "R": fw}[anchor[1]] + dx
    ay = {"B": 0.0, "M": fh / 2, "T": fh}[anchor[0]] + dy
    return (ax, ay)


def corner_of(bbox, anchor):
    x = {"L": bbox[0], "C": (bbox[0] + bbox[2]) / 2, "R": bbox[2]}[anchor[1]]
    y = {"B": bbox[1], "M": (bbox[1] + bbox[3]) / 2, "T": bbox[3]}[anchor[0]]
    return (x, y)


def overlap_area(a, b):
    dx = min(a[2], b[2]) - max(a[0], b[0])
    dy = min(a[3], b[3]) - max(a[1], b[1])
    return dx * dy if dx > 0 and dy > 0 else 0.0


def contains_bbox(outer, inner, tol=0.0):
    return (outer[0] - tol <= inner[0] and outer[1] - tol <= inner[1]
            and outer[2] + tol >= inner[2] and outer[3] + tol >= inner[3])


def intersects(a, b, tol=0.0):
    return (a[0] < b[2] - tol and a[2] > b[0] + tol
            and a[1] < b[3] - tol and a[3] > b[1] + tol)


def bbox_area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


# ---------------------------------------------------------------- relations
REL_SIDES = {"above", "below", "left", "right"}
REL_ALIGN = {"L", "C", "R", "T", "M", "B"}
REL_EPS = 0.011     # bboxes are rounded to 0.1pt; 0.01cm is measurement noise


def relation_id(rel, i):
    return rel.get("id") or f"rel{i}"


def relation_gap(a, b, side):
    if side == "above":
        return a[1] - b[3]
    if side == "below":
        return b[1] - a[3]
    if side == "left":
        return b[0] - a[2]
    return a[0] - b[2]


def relation_align_delta(a, b, align):
    if align == "L":
        return a[0] - b[0]
    if align == "R":
        return a[2] - b[2]
    if align == "C":
        return (a[0] + a[2]) / 2 - (b[0] + b[2]) / 2
    if align == "B":
        return a[1] - b[1]
    if align == "T":
        return a[3] - b[3]
    if align == "M":
        return (a[1] + a[3]) / 2 - (b[1] + b[3]) / 2
    return None


def relation_gap_range(rel):
    tol = float(rel.get("tolerance_cm", 0.15))
    gap = rel.get("gap_cm", 0.0)
    if isinstance(gap, (int, float)):
        return float(gap) - tol, float(gap) + tol
    if isinstance(gap, (list, tuple)) and len(gap) == 2:
        return float(gap[0]), float(gap[1])
    return None, None


GRID = 8               # cells per side over the map frame
DENSE_Q = 0.80         # a cell is "dense" above this quantile of cell counts
DENSE_MIN = 5          # ...and above this absolute count (else the check abstains)
DENSE_FRACTION = 0.5   # share of a label's area that may sit on dense cells


def density_grid(page, fr, n=GRID):
    """Vector/text ink per cell of the map frame (PDF coords, y down).

    Only what the *data* steps drew is counted, so a legend or inset added
    later cannot inflate the grid. Each object counts once, at its bbox centre:
    cheap, robust, and it needs no pixel rendering.
    """
    x0, y0, x1, y1 = fr
    cw, ch = (x1 - x0) / n, (y1 - y0) / n
    cells = [[0] * n for _ in range(n)]
    objs = [d["bbox"] for d in drawing_items(page).values()]
    objs += [s["bbox"] for s in text_items(page).values()]
    for b in objs:
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if not (x0 <= cx <= x1 and y0 <= cy <= y1):
            continue
        j = min(n - 1, int((cx - x0) / cw))
        i = min(n - 1, int((cy - y0) / ch))
        cells[i][j] += 1
    return cells


def dense_cell_set(cells):
    """Top-quantile cells, with an absolute floor.

    A quantile rather than mean+sigma because ink is heavily skewed: coastlines
    pile into a few cells, and mean+sigma then selects nothing at all on a
    normal map. On a flat figure the quantile is < DENSE_MIN and the check
    abstains instead of flagging everything.
    """
    vals = sorted(v for row in cells for v in row)
    thr = max(vals[int(DENSE_Q * (len(vals) - 1))], DENSE_MIN)
    dense = {(i, j) for i, row in enumerate(cells) for j, v in enumerate(row) if v > thr}
    return dense, thr


def dense_fraction(bbox, fr, dense, n=GRID):
    """Share of a bbox's area that falls inside dense cells."""
    x0, y0, x1, y1 = fr
    cw, ch = (x1 - x0) / n, (y1 - y0) / n
    bx0, by0, bx1, by1 = bbox
    area = max(bx1 - bx0, 1e-6) * max(by1 - by0, 1e-6)
    hit = 0.0
    i0 = max(0, int((by0 - y0) / ch)); i1 = min(n - 1, int((by1 - y0) / ch))
    j0 = max(0, int((bx0 - x0) / cw)); j1 = min(n - 1, int((bx1 - x0) / cw))
    if not (x0 <= bx1 and bx0 <= x1 and y0 <= by1 and by0 <= y1):
        return 0.0
    for i in range(i0, i1 + 1):
        for j in range(j0, j1 + 1):
            if (i, j) not in dense:
                continue
            hit += overlap_area((bx0, by0, bx1, by1),
                                (x0 + j * cw, y0 + i * ch,
                                 x0 + (j + 1) * cw, y0 + (i + 1) * ch))
    return hit / area


SIZE_TOL_CM = 0.25
# Which axes of each embellishment does the renderer size explicitly?
# legend: width only (height is GMT's); scalebar: neither (length is in km).
CTRL_SIZE = {"legend": (True, False), "scalebar": (False, False),
             "northarrow": (True, True), "inset": (True, True)}


def check_embellishment(d, el, sid, new_draws, fr, fw, fh, plan,
                        relation_placed=False):
    """G4/G5: placed corner and size of legend/scalebar/northarrow/inset.

    The anchor corner is the one point the renderer controls exactly, so it is
    the FAIL-level assertion; auto-sized dimensions are only WARNed.  An
    element placed by a relation has no plan anchor any more -- its position
    is computed from the reference element at render time -- so G4 is skipped
    and G6 checks the declared relation instead.
    """
    kind = el["type"]
    anchor = el["anchor"].upper()
    draws = [x["bbox"] for x in new_draws]
    if not draws:
        d.add("FAIL", "G4", sid, f"{kind} 没有产生任何矢量绘制",
              "至少 1 个矢量对象", 0)
        return
    if kind == "scalebar":
        # GMT pads the scalebar box well outside the bar itself; drop the
        # outer rect so the measured corner is the bar's corner.
        draws.sort(key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
        if el.get("box", True) and len(draws) > 2:
            draws = draws[:-1]
    obs = to_frame_cm(union_bbox(draws), fr)

    if relation_placed:
        print(f"  [ok] {sid}: {kind} placed by relation (G4 anchor check skipped)")
    else:
        exp = anchor_point(el, fw, fh)
        got = corner_of(obs, anchor)
        # A coordinate is only comparable where the element's edge is pinned:
        # the anchor's own corner, or an axis whose size the renderer sets
        # explicitly.
        ctrl_x, ctrl_y = CTRL_SIZE[kind]
        tx = ctrl_x or anchor[1] in "LR"
        ty = ctrl_y or anchor[0] in "TB"
        dist = math.hypot(got[0] - exp[0] if tx else 0.0,
                          got[1] - exp[1] if ty else 0.0)
        if not (tx or ty):
            return
        if dist > TOL_CM:
            d.add("FAIL", "G4", sid,
                  f"{kind} 锚点 {anchor} 与计划相差 {dist:.2f}cm",
                  [round(v, 2) for v in exp], [round(v, 2) for v in got])
        else:
            print(f"  [ok] {sid}: {kind} anchor Δ {dist:.2f} cm")

    ow, oh = obs[2] - obs[0], obs[3] - obs[1]
    pw, ph = el["size_cm"]
    if kind == "legend":
        if pw and abs(ow - pw) > TOL_CM:
            d.add("FAIL", "G5", sid, f"图例宽度实测 {ow:.2f}cm",
                  f"{pw}cm", f"{ow:.2f}cm")
        if ph and abs(oh - ph) > max(0.5, 0.25 * ph):
            d.add("WARN", "G5", sid,
                  f"图例高度实测 {oh:.2f}cm（高度自适应，计划值只是估算）",
                  f"{ph}cm", f"{oh:.2f}cm")
    elif kind in {"inset", "northarrow"}:
        if pw and abs(ow - pw) > SIZE_TOL_CM:
            d.add("FAIL", "G5", sid, f"{kind} 宽度实测 {ow:.2f}cm", f"{pw}cm", f"{ow:.2f}cm")
        if ph and abs(oh - ph) > SIZE_TOL_CM:
            d.add("FAIL", "G5", sid, f"{kind} 高度实测 {oh:.2f}cm", f"{ph}cm", f"{oh:.2f}cm")
    elif kind == "scalebar":
        span = plan["map"].get("span_km")
        if el.get("length_km") and span:
            want = el["length_km"] / span * fw
            if want and abs(ow - want) > 0.10 * want:
                d.add("WARN", "G5", sid,
                      f"比例尺长度实测 {ow:.2f}cm，按 span {span}km 应为 {want:.2f}cm"
                      "（plan 的 span_km 可能不准）", f"{want:.2f}cm", f"{ow:.2f}cm")


def check_legend_internal(d, step, new_draws, new_spans):
    """T3: layout inside a legend step, independent of plan.json.

    Only sizeable closed rectangles are treated as symbols; the many tiny
    pattern strokes are ignored.  The legend frame is the largest rectangle.
    """
    draws = sorted({tuple(x["bbox"]) for x in new_draws})
    if not draws:
        return
    frame = max(draws, key=bbox_area)
    if bbox_area(frame) < 50:
        return
    fw, fh = frame[2] - frame[0], frame[3] - frame[1]
    content = []
    for b in draws:
        if b == frame:
            continue
        w, h = b[2] - b[0], b[3] - b[1]
        if w < 3 or h < 3 or bbox_area(b) < 12:
            continue
        # A child cannot be almost as large as the legend frame itself.
        if w > 0.90 * fw and h > 0.90 * fh:
            continue
        content.append(b)

    # New text can include page annotations that shifted in the cumulative
    # snapshot; keep only text near/inside this legend box.
    near = (frame[0] - 12, frame[1] - 12, frame[2] + 12, frame[3] + 12)
    spans = [tuple(s["bbox"]) for s in new_spans if intersects(tuple(s["bbox"]), near)]

    # The GMT box is drawn on the frame edge; allow a hair of overshoot.
    outside = [b for b in spans + content if not contains_bbox(frame, b, tol=1.0)]
    if outside:
        d.add("FAIL", "T3", step["id"],
              f"图例有 {len(outside)} 个子对象超出图例框；首个 bbox={outside[0]}",
              "全部子对象在图例框内", [round(v, 1) for v in outside[0]])

    text_hits = [overlap_area(s, b) for s in spans for b in content]
    text_hits = [a for a in text_hits if a > 2.0]
    if text_hits:
        d.add("FAIL", "T3", step["id"],
              f"图例文字压住色块/符号：{len(text_hits)} 处，最大 {max(text_hits):.0f}pt²",
              "文字与色块不重叠", round(max(text_hits), 1))

    draw_hits = []
    for i, a in enumerate(content):
        for b in content[i + 1:]:
            # Border + pattern fill often share a bbox or nest; those are fine.
            if a == b or contains_bbox(a, b, 0.5) or contains_bbox(b, a, 0.5):
                continue
            area = overlap_area(a, b)
            if area > 2.0:
                draw_hits.append(area)
    if draw_hits:
        d.add("FAIL", "T3", step["id"],
              f"图例色块/符号相互重叠：{len(draw_hits)} 对，最大 {max(draw_hits):.0f}pt²",
              "色块互不重叠", round(max(draw_hits), 1))

    # Row pitch: swatches in one column must not be closer than their height.
    groups = {}
    for b in content:
        groups.setdefault(round(b[0], 0), []).append(b)
    worst = None
    for boxes in groups.values():
        if len(boxes) < 2:
            continue
        boxes.sort(key=lambda b: b[1])
        for a, b in zip(boxes, boxes[1:]):
            pitch = b[1] - a[1]
            need = max(a[3] - a[1], b[3] - b[1])
            if pitch < need - 1.0 and (worst is None or pitch - need < worst[0]):
                worst = (pitch - need, pitch, need)
    if worst:
        d.add("WARN", "T3", step["id"],
              f"图例行距 {worst[1]:.1f}pt 小于色块高度 {worst[2]:.1f}pt",
              f">= {worst[2]:.1f}pt", round(worst[1], 1))


def check_relations(d, plan, bboxes, fr):
    """G6: declared relations + acceptance containment, measured post-render."""
    relations = plan.get("relations") or []
    acceptance = plan.get("acceptance") or []
    if not relations and not acceptance:
        return
    if fr is None:
        d.add("WARN", "G6", None,
              "找不到主图框，relations/acceptance 无法换算到图框坐标",
              "主图框", None)
        return
    cm = {k: to_frame_cm(v, fr) for k, v in bboxes.items()}
    rel_accept = {}
    for i, item in enumerate(acceptance):
        check = item.get("check") or {}
        if check.get("type") == "relation":
            rel_accept.setdefault(check.get("ref"), []).append(item.get("id") or f"A{i}")

    def add_relation_defect(sev, rid, msg, expected, observed):
        d.add(sev, "G6", rel.get("a"), msg, expected, observed)
        ids = rel_accept.get(rid)
        if ids:
            d.items[-1]["acceptance"] = ids

    for i, rel in enumerate(relations):
        rid = relation_id(rel, i)
        kind = rel.get("type", "stacked")
        a, b = rel.get("a"), rel.get("b")
        if a not in cm or b not in cm:
            d.add("FAIL", "G6", a,
                  f"relation {rid}: 缺少 {a!r} 或 {b!r} 的实测 bbox"
                  "（元素未渲染/未单独成 step）",
                  "两个 step 均有矢量输出", None)
            continue
        align = rel.get("align")
        tol = float(rel.get("tolerance_cm", 0.15))
        if align:
            delta = relation_align_delta(cm[a], cm[b], align)
            if delta is not None and abs(delta) > tol:
                add_relation_defect("FAIL", rid,
                                    f"relation {rid}: {a} 与 {b} 的 {align} 对齐偏差 "
                                    f"{delta:+.2f}cm",
                                    f"|Δ| <= {tol:.2f}cm", round(delta, 2))
        if kind != "stacked":
            continue
        side = rel.get("side")
        if side not in REL_SIDES:
            d.add("FAIL", "G6", a,
                  f"relation {rid}: stacked 缺少合法 side={side!r}", "above/below/left/right", side)
            continue
        gap = relation_gap(cm[a], cm[b], side)
        lo, hi = relation_gap_range(rel)
        if lo is None:
            d.add("FAIL", "G6", a,
                  f"relation {rid}: gap_cm 非法 {rel.get('gap_cm')!r}",
                  "数字或 [min,max]", rel.get("gap_cm"))
            continue
        if not (lo - REL_EPS <= gap <= hi + REL_EPS):
            add_relation_defect("FAIL", rid,
                                f"relation {rid}: {a} 在 {b} 的 {side} 侧，"
                                f"实测间隙 {gap:.2f}cm",
                                f"{lo:.2f}–{hi:.2f}cm", round(gap, 2))

    fw = (fr[2] - fr[0]) / PT_CM
    fh = (fr[3] - fr[1]) / PT_CM
    for i, item in enumerate(acceptance):
        aid = item.get("id") or f"A{i}"
        check = item.get("check") or {}
        if check.get("type") != "containment":
            continue
        for eid in check.get("elements", []):
            b = cm.get(eid)
            if b is None:
                d.add("FAIL", "G6", eid,
                      f"acceptance {aid}: 缺少 {eid!r} 的实测 bbox", "已渲染元素", None)
                d.items[-1]["acceptance"] = [aid]
                continue
            if b[0] < -1e-6 or b[1] < -1e-6 or b[2] > fw + 1e-6 or b[3] > fh + 1e-6:
                d.add("FAIL", "G6", eid,
                      f"acceptance {aid}: {eid} 超出图框 "
                      f"({b[0]:.2f},{b[1]:.2f},{b[2]:.2f},{b[3]:.2f})",
                      f"0..{fw:.2f} x 0..{fh:.2f}", None)
                d.items[-1]["acceptance"] = [aid]


def _plan_3d(plan):
    """True when the plan asks for a perspective view.

    The axes of a 3D view are not an axis-aligned rectangle, so the G2
    rectangle match cannot apply.  This is a capability switch, not a case
    switch: any plan that declares ``map.perspective`` or ``map.three_d`` gets
    the same treatment.
    """
    m = (plan or {}).get("map")
    return isinstance(m, dict) and bool(m.get("perspective") or m.get("three_d"))


def _panel_gaps(rects, along_y, edge_tol=2.0):
    """Gaps between panel rows (along_y) or columns, in points.

    Grouping by the near edge keeps a 2x2 layout from comparing a right-column
    panel with the next row's left panel, which a flat sorted zip would do.
    """
    near = (lambda r: r[1]) if along_y else (lambda r: r[0])
    far = (lambda r: r[3]) if along_y else (lambda r: r[2])
    bands = []            # [[rect, ...], ...] one band per row/column
    for rect in sorted(rects, key=near):
        if bands and abs(near(rect) - near(bands[-1][0])) <= edge_tol:
            bands[-1].append(rect)
        else:
            bands.append([rect])
    return [(min(near(r) for r in b) - max(far(r) for r in a))
            for a, b in zip(bands, bands[1:])]


def check_panel_frames(d, rects, plan, frame_cm):
    """G2b: composite/panel layout is a contract, not just the first frame.

    A plan may declare ``layout.panels = {rows, cols, gap_cm}``.  When it does,
    the number and size of matching frames are hard checks and the gaps are
    checked to TOL_CM.  Without the declaration we still report multiple
    matching frames, but only as a WARN: a legend/inset can legitimately have
    the same outline size, and the skill should not guess.
    """
    if not plan or not rects:
        return
    panels = (plan.get("layout") or {}).get("panels")
    if panels:
        rows, cols = panels.get("rows"), panels.get("cols")
        if not isinstance(rows, int) or not isinstance(cols, int):
            return
        want = rows * cols
        if len(rects) != want:
            d.add("FAIL", "G2", None,
                  f"检测到 {len(rects)} 个面板图框，计划声明 {rows}x{cols}={want}",
                  f"{want} 个图框", len(rects))
        gap = panels.get("gap_cm", 0.0)
        gx, gy = ((float(gap), float(gap)) if isinstance(gap, (int, float))
                  else (float(gap[0]), float(gap[1])))
        # Vertical gaps between rows, horizontal gaps between columns.
        if rows > 1:
            for gap_pt in _panel_gaps(rects, along_y=True):
                actual = gap_pt / PT_CM
                if abs(actual - gy) > TOL_CM:
                    d.add("FAIL", "G2", None,
                          f"面板竖向间距 {actual:.2f}cm 与计划 {gy:.2f}cm 不符",
                          f"{gy:.2f}cm", f"{actual:.2f}cm")
        if cols > 1:
            for gap_pt in _panel_gaps(rects, along_y=False):
                actual = gap_pt / PT_CM
                if abs(actual - gx) > TOL_CM:
                    d.add("FAIL", "G2", None,
                          f"面板横向间距 {actual:.2f}cm 与计划 {gx:.2f}cm 不符",
                          f"{gx:.2f}cm", f"{actual:.2f}cm")
    elif len(rects) > 1:
        d.add("WARN", "G2", None,
              f"检测到 {len(rects)} 个同尺寸图框；plan.layout.panels 未声明，"
              "无法校验面板数/间距",
              "layout.panels={rows,cols,gap_cm}", len(rects))

    if frame_cm and len(frame_cm) == 2:
        for i, r in enumerate(rects, 1):
            w, h = (r[2] - r[0]) / PT_CM, (r[3] - r[1]) / PT_CM
            if abs(w - float(frame_cm[0])) > TOL_CM or abs(h - float(frame_cm[1])) > TOL_CM:
                d.add("FAIL", "G2", None,
                      f"面板 {i} 图框 {w:.2f}x{h:.2f}cm 与计划 "
                      f"{frame_cm[0]}x{frame_cm[1]}cm 不符",
                      f"{frame_cm[0]}x{frame_cm[1]}cm", f"{w:.2f}x{h:.2f}cm")


def _rgb_tuple(value):
    if value is None:
        return None
    if isinstance(value, int):
        return (((value >> 16) & 255) / 255.0,
                ((value >> 8) & 255) / 255.0,
                (value & 255) / 255.0)
    if isinstance(value, (tuple, list)) and len(value) >= 3:
        return tuple(float(v) for v in value[:3])
    return None


def _same_ink_color(text_color, fill):
    a, b = _rgb_tuple(text_color), _rgb_tuple(fill)
    if a is None or b is None:
        return True
    return max(abs(a[i] - b[i]) for i in range(3)) <= 0.18


def small_filled_marks(page):
    """Filled vector marks small enough to be map points, not map polygons."""
    limit = 0.25 * PT_CM * PT_CM
    out = []
    for drawing in page.get_drawings():
        fill = drawing.get("fill")
        if fill is None:
            continue
        rgb = _rgb_tuple(fill)
        if rgb is not None and min(rgb) >= 0.98:
            continue
        rect = drawing["rect"]
        box = (rect.x0, rect.y0, rect.x1, rect.y1)
        area = bbox_area(box)
        if area <= 0.1 or area > limit:
            continue
        out.append({"bbox": box, "fill": fill})
    return out


def check_text_mark_overlap(d, page):
    """T4: a short text span sitting on top of a same-colour filled mark."""
    marks = small_filled_marks(page)
    if not marks:
        return
    for span in text_items(page).values():
        if span.get("script") or not 6.0 <= float(span.get("size", 0)) <= 12.0:
            continue
        sb = span["bbox"]
        for mark in marks:
            mb = mark["bbox"]
            if not _same_ink_color(span.get("color"), mark.get("fill")):
                continue
            cx, cy = (mb[0] + mb[2]) / 2, (mb[1] + mb[3]) / 2
            if not (sb[0] <= cx <= sb[2] and sb[1] <= cy <= sb[3]):
                continue
            ratio = overlap_area(sb, mb) / max(bbox_area(mb), 1e-6)
            if ratio >= 0.80:
                d.add("FAIL", "T4", None,
                      f"文字 {span['text']!r} 覆盖同色小符号 {ratio:.0%}",
                      "标签与点/符号分离", round(ratio, 2))
                break


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="build/manifest.json")
    ap.add_argument("--plan", default=None, help="plan.json (default: from manifest)")
    ap.add_argument("--out", default="defects.json")
    ap.add_argument("--allow-no-plan", action="store_true",
                    help="legacy mode: run page/text checks without a plan")
    args = ap.parse_args()

    manifest = json.loads(pathlib.Path(args.manifest).read_text())
    plan_path = args.plan or manifest.get("plan")
    plan = json.loads(pathlib.Path(plan_path).read_text()) if plan_path else None
    if plan is None and not args.allow_no_plan:
        print("ERROR: manifest has no plan.json; the pipeline now requires a "
              "minimal plan even for hand-written/template figures. "
              "Pass --allow-no-plan only for legacy artifacts.", file=sys.stderr)
        return 2
    if plan is None:
        print("note: legacy no-plan mode -- only page/text checks run")
    def as_dict(value):
        return value if isinstance(value, dict) else {}

    fig_plan = as_dict(plan.get("figure")) if plan else {}
    map_plan = as_dict(plan.get("map")) if plan else {}
    base_pt = float(fig_plan.get("base_font_pt", 8.0))
    media = fig_plan.get("media", "auto")

    steps_dir = pathlib.Path(args.manifest).parent / "steps"
    d = Defects()
    coverage = []
    steps_mode = manifest.get("steps_mode", "legacy")
    coverage.append({
        "kind": "STEP_ATTRIBUTION",
        "status": "checked",
        "mode": steps_mode,
        "policy": ("frame+raw+elements" if steps_mode == "compact"
                   else "layers+frame+elements"),
        "steps": len(manifest.get("steps") or []),
        "data_layer_attribution": steps_mode != "compact",
    })

    log_audit_data = None
    build_dir = pathlib.Path(args.manifest).parent
    log_path = build_dir / "render.log"
    log_audit_path = build_dir / "log_audit.json"
    if plan_file_for_audit := (pathlib.Path(plan_path).resolve() if plan_path else None):
        if log_path.exists():
            try:
                log_audit_mod = _load_sibling("log_audit")
                log_audit_data = log_audit_mod.audit(
                    log_path, plan_file_for_audit, log_audit_path)
                for entry in log_audit_data.get("warnings", []):
                    rule = "L3" if entry.get("source") == "psconvert" else "L1"
                    count = int(entry.get("count", 1))
                    d.add("WARN", rule, entry.get("module") or None,
                          f"GMT/psconvert 警告×{count}: {entry.get('message', '')}",
                          "无渲染期 warning", entry.get("message"))
                for entry in log_audit_data.get("errors", []):
                    count = int(entry.get("count", 1))
                    d.add("FAIL", "L2", entry.get("module") or None,
                          f"GMT error×{count}: {entry.get('message', '')}",
                          "无渲染期 error", entry.get("message"))
                for entry in log_audit_data.get("mismatches", []):
                    d.add("WARN", "L4", entry.get("module") or None,
                          f"实际命令 {entry.get('option')}={entry.get('observed')!r} "
                          "与 plan 不一致",
                          entry.get("allowed"), entry.get("observed"))
                summary = log_audit_data.get("summary") or {}
                commands = int(summary.get("commands") or 0)
                if commands > 0:
                    coverage.append({
                        "kind": "RENDER_LOG", "status": "checked",
                        "commands": commands,
                        "command_compare": log_audit_data.get("command_compare"),
                    })
                else:
                    coverage.append({
                        "kind": "RENDER_LOG", "status": "unverified",
                        "commands": 0,
                        "reason": ("render.log has no GMT_Call_Command; run the "
                                   "script through run_plot.py/closeout.py --run-script"),
                    })
            except Exception as exc:  # noqa: BLE001
                print(f"  [warn] log audit failed: {exc}", file=sys.stderr)
                coverage.append({"kind": "RENDER_LOG", "status": "unverified",
                                 "reason": str(exc)})
        else:
            coverage.append({"kind": "RENDER_LOG", "status": "unverified",
                             "reason": "build/render.log missing"})

    domain_data = None
    semantic_data = None
    semantic_out = build_dir / "semantic_audit.json"
    if plan_file_for_audit:
        try:
            domain_mod = _load_sibling("data_domain")
            domain_data = domain_mod.audit(plan_file_for_audit)
            domain_out = build_dir / "domain_audit.json"
            domain_out.write_text(json.dumps(
                domain_data, ensure_ascii=False, indent=2))
            for entry in domain_data.get("warnings", []):
                d.add("WARN", "G8", entry.get("layer"),
                      entry.get("message"), entry.get("expected"),
                      entry.get("observed"))
            coverage.extend(domain_data.get("coverage") or [])
        except Exception as exc:  # noqa: BLE001
            print(f"  [warn] data-domain audit failed: {exc}", file=sys.stderr)
            coverage.append({"kind": "DATA_DOMAIN", "status": "unverified",
                             "reason": str(exc)})

    if plan_file_for_audit:
        try:
            semantic_mod = _load_sibling("semantic_audit")
            semantic_data = semantic_mod.audit(
                log_path, plan_file_for_audit, pathlib.Path(args.manifest),
                semantic_out)
            for entry in semantic_data.get("defects") or []:
                d.add(entry.get("severity", "WARN"), entry.get("rule", "G9"),
                      entry.get("element"), entry.get("message"),
                      entry.get("expected"), entry.get("observed"))
                step_file = next((item.get("file") for item in manifest.get("steps") or []
                                  if isinstance(item, dict)
                                  and str(item.get("id")) == str(entry.get("step"))),
                                 None)
                if step_file:
                    d.items[-1]["step"] = f"steps/{step_file}"
            coverage.extend(semantic_data.get("coverage") or [])
        except Exception as exc:  # noqa: BLE001
            print(f"  [warn] semantic audit failed: {exc}", file=sys.stderr)
            coverage.append({"kind": "SEMANTIC_AUDIT", "status": "unverified",
                             "reason": str(exc)})

    # G1 page size.  media="auto" has no printable name, so the renderer
    # records the computed page in manifest.json; fixed media is still checked
    # against its known size.
    first = pymupdf.open(steps_dir / manifest["steps"][0]["file"])[0]
    if media == "auto":
        page_cm = manifest.get("page_cm")
        want = (page_cm[0] * PT_CM, page_cm[1] * PT_CM) if page_cm else None
        label = (f"auto {page_cm[0]:g}x{page_cm[1]:g}cm" if page_cm else "auto")
    else:
        want, label = MEDIA_PT.get(media), media
    if want and (abs(first.rect.width - want[0]) > 2 or abs(first.rect.height - want[1]) > 2):
        d.add("FAIL", "G1", None,
              f"页面 {first.rect.width:.0f}x{first.rect.height:.0f}pt 与 {label} 不符",
              f"{want[0]:.0f}x{want[1]:.0f}pt",
              f"{first.rect.width:.0f}x{first.rect.height:.0f}")
    coverage.append({"kind": "PAGE", "status": "checked", "rule": "G1"})

    # G2 frame.  Match the planned frame size before choosing, so an inset or
    # layout box cannot be mistaken for the map; keep every matching frame so
    # composite figures can check all panels, not only the first.
    final_doc = pymupdf.open(pathlib.Path(args.manifest).parent / pathlib.Path(manifest["final"]).name)
    final = final_doc[0]
    pdf_probe = {
        "pages": final_doc.page_count,
        "page_cm": [round(final.rect.width / PT_CM, 3),
                    round(final.rect.height / PT_CM, 3)],
        "text_spans": len(text_items(final)),
        "drawings": len(drawing_items(final)),
        "images": len(image_items(final)),
    }
    coverage.append({"kind": "PDF_PROBE", "status": "checked"})
    _raw_frame = map_plan.get("frame_cm")
    plan_frame = (_raw_frame if isinstance(_raw_frame, (list, tuple))
                  and len(_raw_frame) == 2
                  and all(isinstance(v, (int, float)) for v in _raw_frame)
                  else None)
    three_d = _plan_3d(plan)
    if three_d:
        # A perspective view has no axis-aligned rectangle, but its visible
        # ink still has a measurable page footprint.
        rects, fr = [], None
    else:
        rects = frame_rects(final, expected=plan_frame)
        fr = rects[0] if rects else None
    content_bbox = None
    if three_d:
        content_bbox = page_ink_bbox(final)
        if content_bbox is None:
            d.add("FAIL", "G2", None,
                  "3D 视图没有可测量的内容墨迹", "至少一个文本/图像/矢量对象", None)
        else:
            page_rect = final.rect
            margins = {
                "left": content_bbox[0] / PT_CM,
                "top": content_bbox[1] / PT_CM,
                "right": (page_rect.width - content_bbox[2]) / PT_CM,
                "bottom": (page_rect.height - content_bbox[3]) / PT_CM,
            }
            overflow = max(-min(margins.values()), 0.0)
            if overflow > 0.05:
                d.add("FAIL", "G2", None,
                      f"3D 内容越出页面 {overflow:.2f}cm",
                      "内容完整落在页面内", f"overflow={overflow:.2f}cm")
            min_margin = min(margins.values())
            planned_margin = float(fig_plan.get("page_margin_cm", 1.5))
            if min_margin < 0.20:
                d.add("FAIL", "G2", None,
                      f"3D 内容距页边仅 {min_margin:.2f}cm",
                      ">= 0.20cm", round(min_margin, 2))
            elif min_margin < 0.50 * planned_margin:
                d.add("WARN", "G2", None,
                      f"3D 内容距页边 {min_margin:.2f}cm，小于计划页边距的一半",
                      f">= {0.50 * planned_margin:.2f}cm", round(min_margin, 2))
            bbox_cm = (
                content_bbox[0] / PT_CM,
                (page_rect.height - content_bbox[3]) / PT_CM,
                content_bbox[2] / PT_CM,
                (page_rect.height - content_bbox[1]) / PT_CM,
            )
            coverage.append({
                "kind": "3D_CONTENT_BBOX", "status": "checked", "rule": "G2",
                "bbox_cm": [round(value, 3) for value in bbox_cm],
            })
            print("3D content: bbox="
                  + ", ".join(f"{value:.2f}" for value in bbox_cm)
                  + f" cm, min page margin={min_margin:.2f}cm")
        coverage.append({
            "kind": "3D_VIEW", "status": "visual_only",
            "requires_visual": "all_visual",
        })
    if fr is None:
        if plan is not None and not three_d:
            d.add("FAIL", "G2", None, "找不到主图框（四条边不完整）", "一个闭合矩形", None)
        elif not plan:
            print("frame: not found (no plan: frame size not asserted)")
        fw = fh = None
    else:
        fw = (fr[2] - fr[0]) / PT_CM
        fh = (fr[3] - fr[1]) / PT_CM
        _raw_fc = map_plan.get("frame_cm")
        _raw_fc = _raw_fc if isinstance(_raw_fc, (list, tuple)) else []
        _fc = [v if isinstance(v, (int, float)) else None for v in _raw_fc]
        plan_fw, plan_fh = (_fc + [None, None])[:2]
        if plan_fw and abs(fw - plan_fw) > TOL_CM:
            d.add("FAIL", "G2", None,
                  f"实测图框宽 {fw:.2f}cm 与计划 {plan_fw}cm 不符", f"{plan_fw}cm", f"{fw:.2f}cm")
        if plan_fh and abs(fh - plan_fh) > TOL_CM:
            d.add("FAIL", "G2", None,
                  f"实测图框高 {fh:.2f}cm 与计划 {plan_fh}cm 不符"
                  f"（投影高度估算错误？）", f"{plan_fh}cm", f"{fh:.2f}cm")
        check_panel_frames(d, rects, plan, plan_frame)
        # A frame can be exactly the planned size and still be clipped by the
        # page.  This is the failure mode where a 7 cm-high map sits on an
        # 8 cm page with 1.5 cm margins; G2 alone never notices.
        page_rect = final.rect
        margin_pt = float(fig_plan.get("page_margin_cm", 1.5)) * PT_CM
        for i, r in enumerate(rects, 1):
            tag = f"面板 {i} " if len(rects) > 1 else ""
            if (r[0] < -0.5 or r[1] < -0.5
                    or r[2] > page_rect.width + 0.5
                    or r[3] > page_rect.height + 0.5):
                d.add("FAIL", "G2", None,
                      f"{tag}图框越出页面（页 {page_rect.width / PT_CM:.2f}x"
                      f"{page_rect.height / PT_CM:.2f}cm）",
                      "图框完整落在页面内", None)
            elif (r[0] < margin_pt - 1 or r[1] < margin_pt - 1
                  or r[2] > page_rect.width - margin_pt + 1
                  or r[3] > page_rect.height - margin_pt + 1):
                d.add("WARN", "G2", None,
                      f"{tag}图框距页边小于 figure.page_margin_cm="
                      f"{fig_plan.get('page_margin_cm', 1.5)}cm",
                      "四周留够页边距", None)

    # D1 needs the ink distribution of the data steps only (frame = last data step)
    cells = None
    density_frame = fr or content_bbox
    if density_frame:
        fps = [s for s in manifest["steps"] if s["kind"] == "frame"]
        if fps:
            frame_pdf = pymupdf.open(steps_dir / fps[-1]["file"])[0]
            cells = density_grid(frame_pdf, density_frame)
            dense, thr = dense_cell_set(cells)
            print(f"density: {GRID}x{GRID}, threshold {thr:.1f}, "
                  f"{len(dense)} dense cells of {GRID * GRID}")
            coverage.append({
                "kind": "D1_CONTENT_DENSITY" if three_d else "D1_FRAME_DENSITY",
                "status": "checked", "rule": "D1",
            })

    # per-step diff
    prev_spans, prev_images, prev_draws = {}, {}, {}
    prev_path = None
    step_bboxes = {}
    step_ink_bboxes = {}
    # Elements whose position is computed from a relation at render time.
    rel_placed = {rel.get("a") for rel in (plan or {}).get("relations") or []}
    for step in manifest["steps"]:
        path = steps_dir / step["file"]
        page = pymupdf.open(path)[0]
        cur_spans, cur_images = text_items(page), image_items(page)
        cur_draws = drawing_items(page)
        if prev_path:
            prev_page = pymupdf.open(prev_path)[0]
            prev_spans, prev_images = text_items(prev_page), image_items(prev_page)
            prev_draws = drawing_items(prev_page)
        else:
            prev_spans, prev_images, prev_draws = {}, {}, {}
        new_spans = [v for k, v in cur_spans.items() if k not in prev_spans]
        new_images = [v for k, v in cur_images.items() if k not in prev_images]
        new_draws = [v for k, v in cur_draws.items() if k not in prev_draws]
        ink_boxes = ([x["bbox"] for x in new_draws]
                     + [x["bbox"] for x in new_images]
                     + [x["bbox"] for x in new_spans])
        if ink_boxes:
            step_ink_bboxes[step["id"]] = union_bbox(ink_boxes)
        prev_path = path
        # Relations target the element's vector footprint.  Text is excluded
        # because adding a legend can shift page annotations in the cumulative
        # PDF, which would otherwise inflate the bbox.
        boxes = [x["bbox"] for x in new_draws]
        if boxes:
            step_bboxes[step["id"]] = union_bbox(boxes)
        if step.get("kind") == "legend":
            check_legend_internal(d, step, new_draws, new_spans)

        el_by_id = {e["id"]: e for e in (plan or {}).get("elements", [])}
        el = el_by_id.get(step["id"])

        # G3 colorbar geometry
        if el and el.get("type") == "colorbar" and fr and new_images:
            bars = [im for im in new_images
                    if max(im["bbox"][2] - im["bbox"][0], im["bbox"][3] - im["bbox"][1]) >
                    4 * max(1.0, min(im["bbox"][2] - im["bbox"][0], im["bbox"][3] - im["bbox"][1]))]
            if not bars:
                bars = new_images
            bar = max(bars, key=lambda im: (im["bbox"][2] - im["bbox"][0]) * (im["bbox"][3] - im["bbox"][1]))
            efr, efw, efh, pidx = resolve_element_frame(el, rects, bar["bbox"])
            obs = to_frame_cm(bar["bbox"], efr or fr)
            exp = expected_bbox(el, efw or fw, efh or fh)
            deltas = [obs[i] - exp[i] for i in range(4)]
            if max(abs(v) for v in deltas) > TOL_CM:
                d.add("FAIL", "G3", step["id"],
                      "色标实际位置/尺寸与计划不符：Δ(x0,y0,x1,y1)="
                      + ", ".join(f"{v:+.2f}" for v in deltas) + " cm",
                      [round(v, 2) for v in exp], [round(v, 2) for v in obs])
            else:
                panel_note = f" (panel {pidx})" if len(rects) > 1 else ""
                print(f"  [ok] {step['id']}: colorbar delta "
                      + ", ".join(f"{v:+.2f}" for v in deltas) + " cm"
                      + panel_note)
            if len(rects) > 1 and not el.get("panel") and not el.get("shared") and pidx > 1:
                d.add("WARN", "G3", step["id"],
                      f"多面板图未声明 element.panel；按最近面板 {pidx} 解释",
                      "在 colorbar 元素上写 \"panel\": N（1-based，行优先）",
                      f"panel {pidx}")
            # G4/G5 embellishments
        if el and el.get("type") in {"legend", "scalebar", "northarrow", "inset"} and fr:
            obs_draws = union_bbox([x["bbox"] for x in new_draws]) if new_draws else None
            efr, efw, efh, pidx = resolve_element_frame(el, rects, obs_draws)
            check_embellishment(d, el, step["id"], new_draws,
                                efr or fr, efw or fw, efh or fh, plan,
                                relation_placed=step["id"] in rel_placed)
            if len(rects) > 1 and not el.get("panel") and not el.get("shared") and pidx > 1:
                d.add("WARN", "G4", step["id"],
                      f"多面板图未声明 element.panel；按最近面板 {pidx} 解释",
                      "在元素上写 \"panel\": N（1-based，行优先）", f"panel {pidx}")

        # G4 for panel tags.  check_embellishment() needs size_cm, which a
        # label does not have; compare the text's anchor corner with the
        # planned frame corner + offset_cm instead.  The tolerance is wider
        # than TOL_CM because GMT justifies by its line box while PyMuPDF
        # reports glyph ink (a few hundredths of a cm apart).
        if el and el.get("type") == "panel_label" and new_spans and fr:
            obs_bbox = union_bbox([s["bbox"] for s in new_spans])
            efr, efw, efh, pidx = resolve_element_frame(el, rects, obs_bbox)
            code = str(el.get("anchor") or "TL").upper()
            got = corner_of(to_frame_cm(obs_bbox, efr or fr), code)
            exp = anchor_point(el, efw or fw, efh or fh)
            dist = math.hypot(got[0] - exp[0], got[1] - exp[1])
            if dist > PANEL_LABEL_TOL_CM:
                d.add("FAIL", "G4", step["id"],
                      f"面板标签锚点 {code} 与计划相差 {dist:.2f}cm",
                      [round(v, 2) for v in exp], [round(v, 2) for v in got])
            else:
                print(f"  [ok] {step['id']}: panel_label anchor Δ {dist:.2f} cm")
            if (len(rects) > 1 and not el.get("panel") and not el.get("shared")
                    and pidx > 1):
                d.add("WARN", "G4", step["id"],
                      f"多面板图未声明 element.panel；按最近面板 {pidx} 解释",
                      "在元素上写 \"panel\": N（1-based，行优先）", f"panel {pidx}")

        # D1 text over dense data.  Only free-standing text: a scalebar's tick
        # numbers (or a colorbar's labels) are inside a controlled element and
        # say nothing about whether an independent label hides data.
        if (el and el.get("type") == "text" and new_spans
                and cells is not None and not el.get("dense_ok")):
            dense, _ = dense_cell_set(cells)
            hits = []
            for s in new_spans:
                frac = dense_fraction(s["bbox"], density_frame, dense)
                if frac > DENSE_FRACTION:
                    hits.append((frac, s["text"]))
            if hits:
                hits.sort(reverse=True)
                worst = hits[0]
                more = f" 等 {len(hits)} 处" if len(hits) > 1 else ""
                d.add("WARN", "D1", step["id"],
                      f"文本 {worst[1]!r}{more} 有 {worst[0]:.0%} 面积压在高密度数据区",
                      f"<{DENSE_FRACTION:.0%}", f"{worst[0]:.0%}")

        # T1 font sizes.  A title/panel/annotation may legitimately be larger
        # than body text; the contract is per step where the plan names one
        # (element.font_pt / element.font, figure.font_sizes), and global only
        # for unstructured/raw steps.
        if new_spans:
            allowed = [base_pt]
            if plan:
                fig = plan["figure"]
                if el:
                    if isinstance(el.get("font_pt"), (int, float)):
                        allowed.append(float(el["font_pt"]))
                    m = re.search(r"(\d+(?:\.\d+)?)p", str(el.get("font", "")))
                    if m:
                        allowed.append(float(m.group(1)))
                    if el.get("type") == "title" and fig.get("title_pt"):
                        allowed.append(float(fig["title_pt"]))
                    if el.get("type") == "panel_label" and fig.get("panel_label_pt"):
                        allowed.append(float(fig["panel_label_pt"]))
                else:
                    for key in ("title_pt", "panel_label_pt"):
                        if fig.get(key):
                            allowed.append(float(fig[key]))
                    # figure.title/subtitle are page furniture: allow the
                    # renderer's defaults when the plan does not spell them out.
                    if fig.get("title") and not fig.get("title_pt"):
                        allowed.append(round(base_pt * 1.25, 1))
                    if fig.get("subtitle"):
                        sub_pt = fig.get("subtitle_pt")
                        if sub_pt is None:
                            sub_pt = round(float(
                                fig.get("title_pt", base_pt * 1.25)) * 0.8, 1)
                        allowed.append(float(sub_pt))
                for value in fig.get("font_sizes") or []:
                    if isinstance(value, (int, float)):
                        allowed.append(float(value))
                if _plan_3d(plan):
                    # GMT scales 3D furniture below FONT_ANNOT_PRIMARY:
                    # oblique axes ~70% (8p -> 5.6pt) and a 3D colorbar's
                    # annotations ~55% (8p -> 4.4pt).  Accept both rungs.
                    base_allowed = list(allowed)
                    allowed += [0.7 * v for v in base_allowed]
                    allowed += [0.55 * v for v in base_allowed]
            allowed = sorted({round(v, 3) for v in allowed})
            ref = "/".join(f"{v:g}" for v in allowed)
            counts = {}
            for s in new_spans:
                if s.get("script"):
                    continue
                counts[round(s["size"], 1)] = counts.get(round(s["size"], 1), 0) + 1
            for size, n in sorted(counts.items()):
                if all(abs(size - a) / a > 0.20 for a in allowed):
                    hint = ""
                    if el and el.get("type") == "colorbar":
                        hint = ("（GMT≥6.5 色标字号按 sqrt(width/15) 缩放；"
                                "用 H=True 或按比例补偿）")
                    d.add("WARN", "T1", step["id"],
                          f"{n} 处文本字号 {size}pt 偏离基准 {ref}pt 超过 20%{hint}",
                          f"{ref}pt", f"{size}pt × {n}")

    # T2 overlap
    final_spans = list(text_items(final).values())
    for i, a in enumerate(final_spans):
        for b in final_spans[i + 1:]:
            area = overlap_area(a["bbox"], b["bbox"])
            if area > 2.0:
                d.add("FAIL", "T2", None,
                      f"文本重叠 {area:.0f}pt²：{a['text']!r} × {b['text']!r}",
                      "面积 0", round(area, 1))

    check_text_mark_overlap(d, final)

    # Raw geometry is an explicit escape hatch.  If the plan supplies a
    # frame-relative bbox, measure it; otherwise keep an unverified coverage
    # entry tied to visual acceptance instead of pretending it was checked.
    fallback_visual = {}
    for fallback in ((plan or {}).get("route") or {}).get("fallbacks") or []:
        if isinstance(fallback, dict) and fallback.get("kind") == "raw_layer":
            fallback_visual[str(fallback.get("target"))] = list(
                fallback.get("requires_visual") or [])
    for layer in (plan or {}).get("layers") or []:
        if not isinstance(layer, dict) or layer.get("type") != "raw":
            continue
        lid = str(layer.get("id") or "raw?")
        observed = step_ink_bboxes.get(layer.get("id"))
        geometry = layer.get("geometry")
        bbox = geometry.get("bbox_cm") if isinstance(geometry, dict) else None
        valid_bbox = (isinstance(bbox, (list, tuple)) and len(bbox) == 4
                      and all(isinstance(v, (int, float)) for v in bbox))
        if valid_bbox and observed is not None and fr is not None:
            obs = to_frame_cm(observed, fr)
            tol = float((geometry or {}).get("tolerance_cm", TOL_CM))
            delta = max(abs(obs[i] - float(bbox[i])) for i in range(4))
            if delta > tol:
                d.add("FAIL", "G7", layer.get("id"),
                      f"raw 图层墨迹 bbox 与计划相差 {delta:.2f}cm",
                      [round(float(v), 3) for v in bbox],
                      [round(v, 3) for v in obs])
            coverage.append({
                "kind": "RAW_GEOMETRY", "target": lid, "status": "checked",
                "rule": "G7", "bbox_cm": [round(v, 3) for v in obs],
            })
        else:
            if valid_bbox and (observed is None or fr is None):
                d.add("WARN", "G7", layer.get("id"),
                      "raw geometry.bbox_cm 已声明，但缺少可换算的步骤墨迹/主图框",
                      "单独 raw step + 主图框", None)
            requires = fallback_visual.get(lid) or "all_visual"
            coverage.append({
                "kind": "RAW_GEOMETRY", "target": lid, "status": "unverified",
                "requires_visual": requires,
            })

    if plan and fr:
        check_relations(d, plan, step_bboxes, fr)
    elif plan and _plan_3d(plan):
        print("relations: skipped (3D view has no rectangular frame; "
              "use acceptance visual items)")

    # Point every defect at the snapshot that introduced it, and at the
    # preview diff when render_figure.py produced one.  Paths are relative to
    # the build directory (manifest.json's parent), so they survive moving the
    # workspace as a whole.
    step_by_id = {}
    for s in manifest["steps"]:
        step_by_id.setdefault(s["id"], s)
    preview_dir = pathlib.Path(args.manifest).parent / "preview"
    preview_by_file = {}
    index_path = preview_dir / "index.json"
    if index_path.exists():
        try:
            preview_by_file = {e["file"]: e for e in
                               json.loads(index_path.read_text()).get("steps", [])}
        except (json.JSONDecodeError, KeyError, TypeError):
            preview_by_file = {}
    for item in d.items:
        s = step_by_id.get(item.get("element"))
        if not s:
            continue
        item["step"] = f"steps/{s['file']}"
        p = preview_by_file.get(s["file"])
        if p and p.get("diff") and (preview_dir / p["diff"]).exists():
            item["diff"] = f"preview/{p['diff']}"

    manifest_file = pathlib.Path(args.manifest).resolve()
    final_file = (pathlib.Path(args.manifest).parent
                  / pathlib.Path(manifest["final"]).name).resolve()
    plan_file = pathlib.Path(plan_path).resolve() if plan_path else None
    result = {
        "schema_version": 2,
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "plan": manifest.get("plan"),
        "manifest": str(manifest_file),
        "fail": len(d.fails()),
        "warn": len([x for x in d.items if x["severity"] == "WARN"]),
        "defects": d.items,
        "coverage": coverage,
        "pdf_probe": pdf_probe,
        "log_audit": ({"summary": log_audit_data.get("summary"),
                       "command_compare": log_audit_data.get("command_compare")}
                      if log_audit_data else None),
        "data_domain": ({"layers": domain_data.get("layers"),
                         "warnings": domain_data.get("warnings"),
                         "thresholds": domain_data.get("thresholds")}
                        if domain_data else None),
        "semantic_audit": ({"summary": semantic_data.get("summary"),
                            "coverage": semantic_data.get("coverage")}
                           if semantic_data else None),
        "plan_sha256": _sha256(plan_file) if plan_file and plan_file.exists() else None,
        "manifest_sha256": _sha256(manifest_file),
        "final_pdf_sha256": _sha256(final_file) if final_file.exists() else None,
        "render_log_sha256": _sha256(log_path) if log_path.exists() else None,
        "log_audit_sha256": _sha256(log_audit_path) if log_audit_path.exists() else None,
        "semantic_audit_sha256": _sha256(semantic_out) if semantic_out.exists() else None,
    }
    pathlib.Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2))

    print(f"frame: {fw:.2f} x {fh:.2f} cm" if fr else "frame: not found")
    for x in d.items:
        print(f"  [{x['severity']}] {x['rule']} {x['element'] or ''}: {x['message']}")
    print(f"-> {result['fail']} FAIL, {result['warn']} WARN  ({args.out})")
    return 0 if not d.fails() else 1


if __name__ == "__main__":
    sys.exit(main())
