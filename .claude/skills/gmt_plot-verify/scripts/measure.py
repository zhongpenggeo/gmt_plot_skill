#!/usr/bin/env python3
"""Measure a rendered figure against plan.json, using step snapshots.

Inputs:  build/manifest.json + build/steps/*.pdf (from render_figure.py)
         build/preview/index.json (optional; adds a diff image to each defect)
Outputs: defects.json (step-level defects carry step/diff, relative to build/)
         + stdout summary

Identity: the k-th snapshot minus the (k-1)-th contains exactly what the k-th
module call drew, so every new text span / image belongs to manifest[k]["id"].
No image recognition, no guessing.

Checks (v0):
  G1  page size matches PS_MEDIA or manifest.page_cm (auto)
  G2  map frame size vs plan map.frame_cm
  G3  colorbar bar bbox vs plan anchor/offset/size, delta in cm
  G4  legend/scalebar/northarrow/inset anchor corner vs plan (0.20 cm)
  G5  their sizes; auto-sized dimensions (legend height, scalebar length)
      are WARN only
  D1  text drawn on top of the densest 20% of an 8x8 ink grid (WARN)
  T1  text span font size vs figure.base_font_pt
  T2  text span pairwise overlap
  T3  legend internal layout: children inside the legend box, text/drawing and
      drawing/drawing overlap, row pitch >= swatch height (plan-independent)
  G6  declared element relations (stacked/aligned) checked on the step bboxes;
      acceptance items can reference a relation or a containment check

If the manifest has no plan (hand-written figures from handwritten_skeleton.py),
only the plan-independent checks run: G1, T1 (base 8pt), T2, T3.  A missing main
frame is not a defect without a plan to compare against.
"""
import argparse
import json
import math
import pathlib
import sys

import pymupdf

PT_CM = 28.3464567
MEDIA_PT = {"A4": (595, 842), "letter": (612, 792)}
TOL_CM = 0.20
SHIFT_SLACK = 0.01          # pdf coords come back as floats; compare with slack


# ---------------------------------------------------------------- extraction
def frame_rect(page, min_side=40):
    """Largest axis-aligned rectangle whose four edges exist as line segments."""
    H, V, rects = [], [], []
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] == "re":
                r = it[1]
                rects.append((r.x0, r.y0, r.x1, r.y1))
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


def text_items(page):
    out = {}
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            for s in line["spans"]:
                bbox = tuple(round(v, 1) for v in s["bbox"])
                out[(s["text"], bbox)] = {"text": s["text"], "bbox": bbox, "size": s["size"]}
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="build/manifest.json")
    ap.add_argument("--plan", default=None, help="plan.json (default: from manifest)")
    ap.add_argument("--out", default="defects.json")
    args = ap.parse_args()

    manifest = json.loads(pathlib.Path(args.manifest).read_text())
    plan_path = args.plan or manifest.get("plan")
    plan = json.loads(pathlib.Path(plan_path).read_text()) if plan_path else None
    if plan is None:
        print("note: no plan.json (hand-written figure) -- running page/text "
              "checks only; plan geometry is not asserted")
    base_pt = float(plan["figure"].get("base_font_pt", 8.0)) if plan else 8.0
    media = plan["figure"].get("media", "auto") if plan else "auto"

    steps_dir = pathlib.Path(args.manifest).parent / "steps"
    d = Defects()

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

    # G2 frame
    final = pymupdf.open(pathlib.Path(args.manifest).parent / pathlib.Path(manifest["final"]).name)[0]
    fr = frame_rect(final)
    if fr is None:
        if plan is not None:
            d.add("FAIL", "G2", None, "找不到主图框（四条边不完整）", "一个闭合矩形", None)
        else:
            print("frame: not found (no plan: frame size not asserted)")
        fw = fh = None
    else:
        fw = (fr[2] - fr[0]) / PT_CM
        fh = (fr[3] - fr[1]) / PT_CM
        plan_fw, plan_fh = (plan["map"].get("frame_cm", [None, None])
                            if plan else (None, None))
        if plan_fw and abs(fw - plan_fw) > TOL_CM:
            d.add("FAIL", "G2", None,
                  f"实测图框宽 {fw:.2f}cm 与计划 {plan_fw}cm 不符", f"{plan_fw}cm", f"{fw:.2f}cm")
        if plan_fh and abs(fh - plan_fh) > TOL_CM:
            d.add("FAIL", "G2", None,
                  f"实测图框高 {fh:.2f}cm 与计划 {plan_fh}cm 不符"
                  f"（投影高度估算错误？）", f"{plan_fh}cm", f"{fh:.2f}cm")

    # D1 needs the ink distribution of the data steps only (frame = last data step)
    cells = None
    if fr:
        fps = [s for s in manifest["steps"] if s["kind"] == "frame"]
        if fps:
            frame_pdf = pymupdf.open(steps_dir / fps[-1]["file"])[0]
            cells = density_grid(frame_pdf, fr)
            dense, thr = dense_cell_set(cells)
            print(f"density: {GRID}x{GRID}, threshold {thr:.1f}, "
                  f"{len(dense)} dense cells of {GRID * GRID}")

    # per-step diff
    prev_spans, prev_images, prev_draws = {}, {}, {}
    prev_path = None
    step_bboxes = {}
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
            obs = to_frame_cm(bar["bbox"], fr)
            exp = expected_bbox(el, fw, fh)
            deltas = [obs[i] - exp[i] for i in range(4)]
            if max(abs(v) for v in deltas) > TOL_CM:
                d.add("FAIL", "G3", step["id"],
                      "色标实际位置/尺寸与计划不符：Δ(x0,y0,x1,y1)="
                      + ", ".join(f"{v:+.2f}" for v in deltas) + " cm",
                      [round(v, 2) for v in exp], [round(v, 2) for v in obs])
            else:
                print(f"  [ok] {step['id']}: colorbar delta "
                      + ", ".join(f"{v:+.2f}" for v in deltas) + " cm")
            # G4/G5 embellishments
        if el and el.get("type") in {"legend", "scalebar", "northarrow", "inset"} and fr:
            check_embellishment(d, el, step["id"], new_draws, fr, fw, fh, plan,
                                relation_placed=step["id"] in rel_placed)

        # D1 text over dense data.  Only free-standing text: a scalebar's tick
        # numbers (or a colorbar's labels) are inside a controlled element and
        # say nothing about whether an independent label hides data.
        if (el and el.get("type") == "text" and new_spans
                and cells is not None and not el.get("dense_ok")):
            dense, _ = dense_cell_set(cells)
            hits = []
            for s in new_spans:
                frac = dense_fraction(s["bbox"], fr, dense)
                if frac > DENSE_FRACTION:
                    hits.append((frac, s["text"]))
            if hits:
                hits.sort(reverse=True)
                worst = hits[0]
                more = f" 等 {len(hits)} 处" if len(hits) > 1 else ""
                d.add("WARN", "D1", step["id"],
                      f"文本 {worst[1]!r}{more} 有 {worst[0]:.0%} 面积压在高密度数据区",
                      f"<{DENSE_FRACTION:.0%}", f"{worst[0]:.0%}")

        # T1 font sizes.  The plan may declare larger title/panel sizes;
        # those are expected, not deviations.
        if new_spans:
            allowed = [base_pt]
            if plan:
                for key in ("title_pt", "panel_label_pt"):
                    if plan["figure"].get(key):
                        allowed.append(float(plan["figure"][key]))
            ref = "/".join(f"{v:g}" for v in allowed)
            counts = {}
            for s in new_spans:
                counts[round(s["size"], 1)] = counts.get(round(s["size"], 1), 0) + 1
            for size, n in sorted(counts.items()):
                if all(abs(size - a) / a > 0.20 for a in allowed):
                    d.add("WARN", "T1", step["id"],
                          f"{n} 处文本字号 {size}pt 偏离基准 {ref}pt 超过 20%",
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

    if plan:
        check_relations(d, plan, step_bboxes, fr)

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

    result = {"plan": manifest.get("plan"), "fail": len(d.fails()),
              "warn": len([x for x in d.items if x["severity"] == "WARN"]),
              "defects": d.items}
    pathlib.Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2))

    print(f"frame: {fw:.2f} x {fh:.2f} cm" if fr else "frame: not found")
    for x in d.items:
        print(f"  [{x['severity']}] {x['rule']} {x['element'] or ''}: {x['message']}")
    print(f"-> {result['fail']} FAIL, {result['warn']} WARN  ({args.out})")
    return 0 if not d.fails() else 1


if __name__ == "__main__":
    sys.exit(main())