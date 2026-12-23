#!/usr/bin/env python3
"""Check build/out.pdf against plan.json.

Asserts, without any image recognition:
  1. page size is the declared PS_MEDIA (crop=False must be used for measurement)
  2. the number of panel frames equals nrows*ncols, found from vector line segments
  3. every panel carries >= expected_min_spans numeric annotations
     (this is what catches the "frame='lrtb' -> four empty frames, no error" trap)
  4. every element's label text exists somewhere on the page

    python check.py [pdf] [plan.json]
"""
import json
import pathlib
import re
import sys

import pymupdf

HERE = pathlib.Path(__file__).resolve().parent
TOL = 1.0                 # pt, coordinate clustering tolerance
MIN_LEN_RATIO = 0.08      # a frame edge spans at least 8% of the page
MEDIA_PT = {"A4": (595, 842), "letter": (612, 792)}


def frame_lines(page):
    """Collect axis-aligned horizontal/vertical line segments long enough to be frame edges."""
    h, v = [], []
    for drawing in page.get_drawings():
        for item in drawing["items"]:
            if item[0] != "l":
                continue
            p1, p2 = item[1], item[2]
            if abs(p1.y - p2.y) < 0.6 and abs(p1.x - p2.x) > MIN_LEN_RATIO * page.rect.width:
                h.append((p1.y, min(p1.x, p2.x), max(p1.x, p2.x)))
            elif abs(p1.x - p2.x) < 0.6 and abs(p1.y - p2.y) > MIN_LEN_RATIO * page.rect.height:
                v.append((p1.x, min(p1.y, p2.y), max(p1.y, p2.y)))
    return h, v


def cluster(values, tol=TOL):
    out = []
    for value in sorted(values):
        if out and value - out[-1] <= tol:
            continue
        out.append(value)
    return out


def find_panels(page, min_side=40):
    """Return axis-aligned rectangles whose four edges are all present as line segments."""
    h, v = frame_lines(page)
    ys, xs = cluster([seg[0] for seg in h]), cluster([seg[0] for seg in v])

    def edge_h(y, x0, x1):
        return any(abs(y - s[0]) <= TOL and s[1] <= x0 + TOL and s[2] >= x1 - TOL for s in h)

    def edge_v(x, y0, y1):
        return any(abs(x - s[0]) <= TOL and s[1] <= y0 + TOL and s[2] >= y1 - TOL for s in v)

    rects = []
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            x0, x1, y0, y1 = xs[i], xs[i + 1], ys[j], ys[j + 1]
            if min(x1 - x0, y1 - y0) < min_side:      # drops thin bars such as a colorbar
                continue
            if edge_h(y0, x0, x1) and edge_h(y1, x0, x1) and edge_v(x0, y0, y1) and edge_v(x1, y0, y1):
                rects.append((x0, y0, x1, y1))
    return sorted(rects, key=lambda r: (round(r[1]), r[0]))


def main(pdf, plan_path):
    plan = json.loads(pathlib.Path(plan_path).read_text())
    page = pymupdf.open(pdf)[0]
    problems = []

    want = MEDIA_PT.get(plan["canvas"]["media"])
    if want and (abs(page.rect.width - want[0]) > 2 or abs(page.rect.height - want[1]) > 2):
        problems.append(
            f"page {page.rect.width:.0f}x{page.rect.height:.0f} != {want[0]}x{want[1]} "
            f"(savefig must use crop=False + PS_MEDIA)"
        )

    rects = find_panels(page)
    n_panels = plan["subplot"]["nrows"] * plan["subplot"]["ncols"]
    if len(rects) != n_panels:
        problems.append(f"panel frames: found {len(rects)}, expected {n_panels}")

    spans = [
        (s["text"], (s["bbox"][0] + s["bbox"][2]) / 2, (s["bbox"][1] + s["bbox"][3]) / 2)
        for block in page.get_text("dict")["blocks"]
        for line in block.get("lines", [])
        for s in line["spans"]
    ]
    centers = [((x0 + x1) / 2, (y0 + y1) / 2) for x0, y0, x1, y1 in rects]

    for i, panel in enumerate(plan["panels"]):
        if i >= len(rects):
            break
        nums = []
        for text, cx, cy in spans:
            if not re.fullmatch(r"[−-]?\d+(\.\d+)?", text):
                continue
            dist = [((cx - ax) ** 2 + (cy - ay) ** 2) ** 0.5 for ax, ay in centers]
            if dist and dist[i] == min(dist) and dist[i] < 150:
                nums.append(text)
        if len(nums) < panel["expected_min_spans"]:
            problems.append(
                f"panel {panel['id']}: {len(nums)} numeric annotations, "
                f"need >= {panel['expected_min_spans']} (empty panel / wrong frame spec)"
            )

    for el in plan["elements"]:
        label = el.get("label_text")
        if label and not any(label in text for text, _, _ in spans):
            problems.append(f"element {el['id']}: label {label!r} not found")

    print(f"panels={len(rects)} spans={len(spans)}")
    if problems:
        print("FAIL")
        for problem in problems:
            print("  -", problem)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    pdf = sys.argv[1] if len(sys.argv) > 1 else str(HERE / "build/out.pdf")
    plan = sys.argv[2] if len(sys.argv) > 2 else str(HERE / "plan.json")
    sys.exit(main(pdf, plan))