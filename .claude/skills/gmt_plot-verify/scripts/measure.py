#!/usr/bin/env python3
"""Measure a rendered figure against plan.json, using step snapshots.

Inputs:  build/manifest.json + build/steps/*.pdf (from render_figure.py)
Outputs: defects.json + stdout summary

Identity: the k-th snapshot minus the (k-1)-th contains exactly what the k-th
module call drew, so every new text span / image belongs to manifest[k]["id"].
No image recognition, no guessing.

Checks (v0):
  G1  page size matches PS_MEDIA             (else coordinates are meaningless)
  G2  colorbar bar bbox vs plan anchor/offset/size, delta in cm
  T1  text span font size vs figure.base_font_pt
  T2  text span pairwise overlap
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

    def edge_h(y, x0, x1):
        return any(abs(y - s[0]) <= 1.0 and s[1] <= x0 + 1 and s[2] >= x1 - 1 for s in H)

    def edge_v(x, y0, y1):
        return any(abs(x - s[0]) <= 1.0 and s[1] <= y0 + 1 and s[2] >= y1 - 1 for s in V)

    candidates = list(rects)
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            x0, x1, y0, y1 = xs[i], xs[i + 1], ys[j], ys[j + 1]
            if min(x1 - x0, y1 - y0) < min_side:
                continue
            if edge_h(y0, x0, x1) and edge_h(y1, x0, x1) and edge_v(x0, y0, y1) and edge_v(x1, y0, y1):
                candidates.append((x0, y0, x1, y1))
    candidates = [r for r in candidates if min(r[2] - r[0], r[3] - r[1]) >= min_side]
    if not candidates:
        return None
    return max(candidates, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))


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


def overlap_area(a, b):
    dx = min(a[2], b[2]) - max(a[0], b[0])
    dy = min(a[3], b[3]) - max(a[1], b[1])
    return dx * dy if dx > 0 and dy > 0 else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="build/manifest.json")
    ap.add_argument("--plan", default=None, help="plan.json (default: from manifest)")
    ap.add_argument("--out", default="defects.json")
    args = ap.parse_args()

    manifest = json.loads(pathlib.Path(args.manifest).read_text())
    plan = json.loads(pathlib.Path(args.plan or manifest["plan"]).read_text())
    base_pt = float(plan["figure"].get("base_font_pt", 8.0))
    media = plan["figure"].get("media", "A4")

    steps_dir = pathlib.Path(args.manifest).parent / "steps"
    d = Defects()

    # G1 page size
    first = pymupdf.open(steps_dir / manifest["steps"][0]["file"])[0]
    want = MEDIA_PT.get(media)
    if want and (abs(first.rect.width - want[0]) > 2 or abs(first.rect.height - want[1]) > 2):
        d.add("FAIL", "G1", None,
              f"页面 {first.rect.width:.0f}x{first.rect.height:.0f}pt 与 {media} 不符",
              f"{want[0]}x{want[1]}pt", f"{first.rect.width:.0f}x{first.rect.height:.0f}")

    # G2 frame
    final = pymupdf.open(pathlib.Path(args.manifest).parent / pathlib.Path(manifest["final"]).name)[0]
    fr = frame_rect(final)
    if fr is None:
        d.add("FAIL", "G2", None, "找不到主图框（四条边不完整）", "一个闭合矩形", None)
        fw = fh = None
    else:
        fw = (fr[2] - fr[0]) / PT_CM
        fh = (fr[3] - fr[1]) / PT_CM
        plan_fw, plan_fh = plan["map"].get("frame_cm", [None, None])
        if plan_fw and abs(fw - plan_fw) > TOL_CM:
            d.add("FAIL", "G2", None,
                  f"实测图框宽 {fw:.2f}cm 与计划 {plan_fw}cm 不符", f"{plan_fw}cm", f"{fw:.2f}cm")
        if plan_fh and abs(fh - plan_fh) > TOL_CM:
            d.add("FAIL", "G2", None,
                  f"实测图框高 {fh:.2f}cm 与计划 {plan_fh}cm 不符"
                  f"（投影高度估算错误？）", f"{plan_fh}cm", f"{fh:.2f}cm")

    # per-step diff
    prev_spans, prev_images = {}, {}
    prev_path = None
    for step in manifest["steps"]:
        path = steps_dir / step["file"]
        page = pymupdf.open(path)[0]
        cur_spans, cur_images = text_items(page), image_items(page)
        prev_spans = text_items(pymupdf.open(prev_path)[0]) if prev_path else {}
        prev_images = image_items(pymupdf.open(prev_path)[0]) if prev_path else {}
        new_spans = [v for k, v in cur_spans.items() if k not in prev_spans]
        new_images = [v for k, v in cur_images.items() if k not in prev_images]
        prev_path = path

        el_by_id = {e["id"]: e for e in plan.get("elements", [])}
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
            if el.get("cpt") and el.get("label"):
                pass

        # T1 font sizes
        if new_spans:
            counts = {}
            for s in new_spans:
                counts[round(s["size"], 1)] = counts.get(round(s["size"], 1), 0) + 1
            for size, n in sorted(counts.items()):
                if abs(size - base_pt) / base_pt > 0.20:
                    d.add("WARN", "T1", step["id"],
                          f"{n} 处文本字号 {size}pt 偏离 base {base_pt:g}pt 超过 20%",
                          f"{base_pt:g}pt", f"{size}pt × {n}")

    # T2 overlap
    final_spans = list(text_items(final).values())
    for i, a in enumerate(final_spans):
        for b in final_spans[i + 1:]:
            area = overlap_area(a["bbox"], b["bbox"])
            if area > 2.0:
                d.add("FAIL", "T2", None,
                      f"文本重叠 {area:.0f}pt²：{a['text']!r} × {b['text']!r}",
                      "面积 0", round(area, 1))

    result = {"plan": manifest["plan"], "fail": len(d.fails()),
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