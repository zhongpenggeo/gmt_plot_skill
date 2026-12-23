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

If the manifest has no plan (hand-written figures from handwritten_skeleton.py),
only the plan-independent checks run: G1, T1 (base 8pt), T2.  A missing main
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


def check_embellishment(d, el, sid, new_draws, fr, fw, fh, plan):
    """G4/G5: placed corner and size of legend/scalebar/northarrow/inset.

    The anchor corner is the one point the renderer controls exactly, so it is
    the FAIL-level assertion; auto-sized dimensions are only WARNed.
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

    exp = anchor_point(el, fw, fh)
    got = corner_of(obs, anchor)
    # A coordinate is only comparable where the element's edge is pinned: the
    # anchor's own corner, or an axis whose size the renderer sets explicitly.
    ctrl_x, ctrl_y = CTRL_SIZE[kind]
    tx = ctrl_x or anchor[1] in "LR"
    ty = ctrl_y or anchor[0] in "TB"
    dist = math.hypot(got[0] - exp[0] if tx else 0.0, got[1] - exp[1] if ty else 0.0)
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
            check_embellishment(d, el, step["id"], new_draws, fr, fw, fh, plan)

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