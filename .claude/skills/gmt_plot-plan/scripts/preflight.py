#!/usr/bin/env python3
"""Pre-render arithmetic checks for a GMT plan.json.

Runs before any rendering: reads plan.json, applies R1-R17, writes violations.
No GMT, no images, no dependencies. ~1 ms.

    python preflight.py plan.json [--json report.json] [--strict]

Exit code: 0 = no FAIL (WARN allowed), 1 = at least one FAIL.

plan.json 的最小结构（单位：cm / pt）

    {
      "figure": {"width_cm": 17.5, "media": "auto", "page_margin_cm": 1.5,
                 "dpi": 600, "base_font_pt": 8, "title_pt": 10,
                 "panel_label_pt": 10.4, "panel_label_bold": true},
      "map": {"region": [105,125,3,25], "projection": "M15c",
              "frame_cm": [15.0, 13.6], "span_km": 2200,
              "oblique": false, "color_layers": 1},
      "layout": {"grid": [4,4], "blank_cells": [[0,3],[1,3]]},
      "elements": [
        {"id":"colorbar_main","type":"colorbar","on":true,"cpt":"geo",
         "label":"Elevation (m)","anchor":"MR","offset_cm":[0.8,0],
         "size_cm":[0.3,10.5]},
        {"id":"legend_events","type":"legend","on":true,"anchor":"TR",
         "offset_cm":[-0.4,-0.4],"size_cm":[4.0,3.0],"cells":[[0,3],[1,3]]},
        {"id":"scalebar","type":"scalebar","on":true,"anchor":"BL",
         "offset_cm":[0.6,0.6],"size_cm":[4.0,0.4],"length_km":600},
        {"id":"northarrow","type":"northarrow","on":true,"anchor":"TL",
         "offset_cm":[0.6,-0.6],"size_cm":[1.2,1.2]},
        {"id":"inset_scs","type":"inset","on":false,"anchor":"BR",
         "offset_cm":[-0.3,0.3],"size_cm":[3.5,3.0]},
        {"id":"sym_events","type":"symbol","kind":"circle","size_cm":0.25,
         "coverage_frac":0.03}
      ]
    }

几何约定（与 GMT -Dj 一致）：锚点取 frame 的 TL/TC/TR/ML/MC/MR/BL/BC/BR，
元素的同名点放在该处，再加 offset_cm（正 = 右/上）。因此**往图框内侧放就用负偏移**，
色标这类放在框外的元素用正的水平偏移。

规则（阈值来自 references/layout-guide.md 与期刊制图惯例）
  R1  色标长边 = 图框对应边 × 0.60~0.80
  R2  色标短边（厚度）0.25~0.45 cm，标准 0.30
  R3  色标与图框的净距 >= max(0.3, 0.03×短边, 标注高+0.15)；< 0.5 记 WARN
  R4  图例宽 3.0~5.0 cm，高 <= 0.30×图框高
  R5  图例/比例尺/指北针/插图锚点互不相同，且两两 bbox 不相交
  R6  比例尺长度 = 图幅跨度 × 0.25~0.35，且为 1/2/5 × 10^n
  R7  指北针 0.8~2.0 cm；斜轴/极射投影必须开
  R8  插图面积 = 图框面积 × 0.08~0.15
  R9  框内元素四边距图框 >= max(0.3, 0.02×短边)；框外元素不得压框
  R10 字号 base ∈ [6.5,10] pt 且 base/图宽 ∈ [0.40,0.80] pt/cm
  R11 标题 1.2~1.4×base；面板标签 >= 1.3×base 且加粗
  R12 点/方块符号 <= 0.35 cm，箭头 <= 0.6 cm，单类覆盖 <= 5% 图框面积
  R13 元素占用格必须落在空白格里
  R14 每个色标必须有标签；不同 CPT <= 2；有颜色映射图层就必须有色标
  R15 页面只能是 auto/A4/letter；auto 的 page_margin_cm ∈ [0.2, 3]
  R16 含中文文本时必须声明 figure.cjk_ready=true 和 figure.cjk_font
  R17 raw 图层不可几何测量（WARN；渲染器原样输出，稳定后应补结构化分支）
"""
import argparse
import json
import math
import re
import sys
from pathlib import Path

INSIDE_TYPES = {"legend", "scalebar", "northarrow", "inset"}
TEXT_KEYS = {"frame", "label", "text", "title", "subtitle", "caption"}
CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]")


def text_values(obj, key=None):
    """Yield (key, string) for fields that end up as GMT text.

    Prose fields such as note/_demo are deliberately not in TEXT_KEYS: a
    Chinese explanation in the plan is fine, Chinese drawn on the map is not
    unless CJK support was declared.
    """
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from text_values(v, k)
    elif isinstance(obj, list):
        for v in obj:
            yield from text_values(v, key)
    elif isinstance(obj, str) and key in TEXT_KEYS:
        yield key, obj
# GMT 两字符对齐码：第一位是垂直方向（T/M/B），第二位是水平方向（L/C/R）
ANCHOR_FX = {"L": 0.0, "C": 0.5, "R": 1.0}
ANCHOR_FY = {"T": 1.0, "M": 0.5, "B": 0.0}
GEOMETRIC = {"colorbar", "legend", "scalebar", "northarrow", "inset"}
SIDES = {"colorbar": ("L", "R", "T", "B")}


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, rule, element, msg, expected=None, got=None):
        self.items.append({"level": level, "rule": rule, "element": element,
                           "message": msg, "expected": expected, "observed": got})

    def fails(self):
        return [i for i in self.items if i["level"] == "FAIL"]

    def warns(self):
        return [i for i in self.items if i["level"] == "WARN"]


def element_bbox(el, frame_w, frame_h):
    """Element bbox in frame coordinates (origin = frame lower-left, cm)."""
    anchor = el.get("anchor", "MC").upper()
    if len(anchor) != 2 or anchor[1] not in ANCHOR_FX or anchor[0] not in ANCHOR_FY:
        return None
    size = el.get("size_cm") or []
    if not isinstance(size, (list, tuple)) or len(size) != 2 or None in size:
        return None
    ew, eh = float(size[0]), float(size[1])
    dx, dy = (el.get("offset_cm") or [0.0, 0.0])[:2]
    ax = {"L": 0.0, "C": frame_w / 2, "R": frame_w}[anchor[1]] + float(dx)
    ay = {"B": 0.0, "M": frame_h / 2, "T": frame_h}[anchor[0]] + float(dy)
    fx, fy = ANCHOR_FX[anchor[1]], ANCHOR_FY[anchor[0]]
    x0 = ax - fx * ew
    y0 = ay - fy * eh
    return (x0, y0, x0 + ew, y0 + eh)


def intersects(a, b, tol=0.0):
    return (a[0] < b[2] - tol and a[2] > b[0] + tol
            and a[1] < b[3] - tol and a[3] > b[1] + tol)


def rect_gap(a, b):
    """两个矩形之间的最短距离；相交或相切为 0。"""
    dx = max(b[0] - a[2], a[0] - b[2], 0.0)
    dy = max(b[1] - a[3], a[1] - b[3], 0.0)
    return math.hypot(dx, dy)


def nice_number(v):
    if v <= 0:
        return False
    mant = v / 10 ** math.floor(math.log10(v))
    return any(abs(mant - m) < 1e-6 for m in (1.0, 2.0, 5.0))


def run(plan):
    r = Report()
    fig = plan.get("figure", {})
    m = plan.get("map", {})
    layout = plan.get("layout", {})
    els = [e for e in plan.get("elements", []) if e.get("on", True)]

    # ---- R15 page policy -------------------------------------------------
    media = fig.get("media", "auto")
    if media not in {"auto", "A4", "letter"}:
        r.add("FAIL", "R15", None, f"figure.media={media!r} 不受支持",
              "auto / A4 / letter", media)
    margin = fig.get("page_margin_cm", 1.5)
    if not isinstance(margin, (int, float)) or not 0.2 <= float(margin) <= 3.0:
        r.add("FAIL", "R15", None,
              f"figure.page_margin_cm={margin!r} 超出 [0.2, 3.0]cm",
              "0.2–3.0cm（默认 1.5）", margin)

    # ---- R16 CJK preflight ----------------------------------------------
    cjk = sorted({s for k, s in text_values(plan) if CJK_RE.search(s)})
    if cjk:
        if not fig.get("cjk_ready"):
            r.add("FAIL", "R16", None,
                  "plan 含中文图上文字，但未声明 figure.cjk_ready=true；"
                  "本机默认不会配置 GMT 的 CJK 字体/编码链",
                  "figure.cjk_ready=true + cjk_font（或改用英文标签）",
                  f"{len(cjk)} 条中文文本，例：{cjk[0]!r}")
        elif not fig.get("cjk_font"):
            r.add("FAIL", "R16", None, "figure.cjk_ready=true 但缺少 figure.cjk_font",
                  "字体族名，如 'Noto Sans CJK SC'", None)

    # ---- R17 raw layers --------------------------------------------------
    # A raw layer is a controlled escape hatch: the code is emitted verbatim
    # and snapshotted, but measure.py has no geometry contract for it.
    for layer in plan.get("layers", []):
        if layer.get("type") == "raw":
            r.add("WARN", "R17", layer.get("id"),
                  "raw 图层按原样输出，不参与几何测量（G3/G4/D1 不检查）",
                  "优先用结构化图层；稳定后补渲染器分支", None)

    width = fig.get("width_cm")
    base = fig.get("base_font_pt")
    frame = m.get("frame_cm") or []
    if len(frame) != 2 or not all(isinstance(v, (int, float)) and v > 0 for v in frame):
        r.add("WARN", "R0", None,
              "map.frame_cm 未声明或非法，所有依赖图框尺寸的规则（R1-R9,R12）被跳过",
              "map.frame_cm: [w_cm, h_cm]", frame)
        return r
    fw, fh = float(frame[0]), float(frame[1])
    short = min(fw, fh)
    margin = max(0.3, 0.02 * short)
    ann_h = float(base or 8.0) * 0.0353          # pt -> cm, 8pt ≈ 0.28 cm

    # ---- R10 / R11 typography -------------------------------------------
    if base is None:
        r.add("WARN", "R10", None, "未声明 figure.base_font_pt，字号规则被跳过")
    else:
        base = float(base)
        if not 6.5 <= base <= 10:
            r.add("FAIL", "R10", None, f"基础字号 {base:g}pt 超出 [6.5, 10]pt",
                  "6.5–10 pt", base)
        if width:
            ratio = base / float(width)
            if not 0.40 <= ratio <= 0.80:
                r.add("FAIL", "R10", None,
                      f"字号/图宽 = {ratio:.2f} pt/cm，超出 [0.40, 0.80]",
                      "0.40–0.80 pt/cm（8pt/16cm ≈ 0.50）", round(ratio, 2))
        if fig.get("title_pt") is not None:
            tr = float(fig["title_pt"]) / base
            if not 1.2 <= tr <= 1.4:
                r.add("FAIL", "R11", None, f"标题/正文 = {tr:.2f}，超出 [1.2, 1.4]",
                      "1.2–1.4×", round(tr, 2))
        if fig.get("panel_label_pt") is not None:
            pr = float(fig["panel_label_pt"]) / base
            if pr < 1.3:
                r.add("FAIL", "R11", None, f"面板标签/正文 = {pr:.2f}，低于 1.3",
                      ">= 1.3×（出版级常用 1.3–1.6×）", round(pr, 2))
            if fig.get("panel_label_bold") is False:
                r.add("WARN", "R11", None, "面板标签未加粗", "加粗", "normal")

    # ---- element geometry ------------------------------------------------
    bboxes = {}
    for el in els:
        bbox = element_bbox(el, fw, fh)
        if bbox is None:
            if el.get("type") in GEOMETRIC:
                r.add("WARN", "R0", el.get("id"), "缺少 anchor 或 size_cm，几何规则跳过")
            continue
        bboxes[el.get("id")] = bbox

    for el in els:
        eid, etype = el.get("id"), el.get("type")
        bbox = bboxes.get(eid)

        if etype == "colorbar" and bbox:
            x0, y0, x1, y1 = bbox
            vertical = (el.get("anchor", "MR")[1] in "LR")
            long_dim = (y1 - y0) if vertical else (x1 - x0)
            thick = (x1 - x0) if vertical else (y1 - y0)
            ref = fh if vertical else fw
            ratio = long_dim / ref
            if not 0.60 <= ratio <= 0.80:
                r.add("FAIL", "R1", eid,
                      f"色标长边 {long_dim:.2f}cm = 图框 {'高' if vertical else '宽'}的 {ratio:.0%}",
                      "60–80%", f"{ratio:.0%}")
            if not 0.25 <= thick <= 0.45:
                r.add("FAIL", "R2", eid, f"色标厚度 {thick:.2f}cm 超出 [0.25, 0.45]",
                      "0.30cm（宽图 0.40cm）", round(thick, 2))
            elif abs(thick - (0.40 if (width and float(width) > 18) else 0.30)) > 0.01:
                r.add("WARN", "R2", eid, f"色标厚度 {thick:.2f}cm 偏离标准值",
                      "0.40cm" if (width and float(width) > 18) else "0.30cm", round(thick, 2))

            if x0 >= fw:
                gap = x0 - fw
            elif x1 <= 0:
                gap = -x1
            elif y0 >= fh:
                gap = y0 - fh
            elif y1 <= 0:
                gap = -y1
            else:
                gap = -1.0
            need = max(0.3, 0.03 * short, ann_h + 0.15)
            if gap <= 0:
                r.add("FAIL", "R9", eid, "色标压在图框上", f">= {need:.2f}cm 净距", f"{gap:.2f}cm")
            elif gap < need:
                r.add("FAIL", "R3", eid,
                      f"色标与图框净距 {gap:.2f}cm 小于所需 {need:.2f}cm"
                      f"（含标注高 {ann_h:.2f}cm）",
                      f">= {need:.2f}cm（推荐 0.5–1.0）", round(gap, 2))
            elif gap < 0.5:
                r.add("WARN", "R3", eid, f"色标净距 {gap:.2f}cm，低于推荐下限 0.50cm",
                      "0.5–1.0cm", round(gap, 2))

            if not el.get("label"):
                r.add("FAIL", "R14", eid, "色标缺少 label（单位/物理量）", "非空字符串", None)

        elif etype == "legend" and bbox:
            w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
            if not 3.0 <= w <= 5.0:
                r.add("FAIL", "R4", eid, f"图例宽 {w:.2f}cm 超出 [3.0, 5.0]",
                      "3.0–5.0cm", round(w, 2))
            if h > 0.30 * fh:
                r.add("FAIL", "R4", eid, f"图例高 {h:.2f}cm 超过图框高 30%",
                      f"<= {0.30 * fh:.2f}cm", round(h, 2))

        elif etype == "scalebar":
            km, span = el.get("length_km"), m.get("span_km")
            if km and span:
                ratio = float(km) / float(span)
                # 0.20–0.40 is the hard range; the 0.25–0.35 sweet spot is a WARN
                # because some spans have no nice number inside it at all
                # (span 2224 km: 500 km = 22%, 1000 km = 45%).
                if not 0.20 <= ratio <= 0.40:
                    r.add("FAIL", "R6", eid,
                          f"比例尺 {km}km 占图幅跨度 {span}km 的 {ratio:.0%}",
                          "20–40%", f"{ratio:.0%}")
                elif not 0.25 <= ratio <= 0.35:
                    r.add("WARN", "R6", eid,
                          f"比例尺 {km}km 占图幅跨度 {span}km 的 {ratio:.0%}，不在 25–35%",
                          "25–35%", f"{ratio:.0%}")
                if not nice_number(float(km)):
                    r.add("FAIL", "R6", eid, f"比例尺 {km}km 不是 1/2/5×10^n",
                          "取整到 1/2/5", km)
            else:
                r.add("WARN", "R6", eid, "缺少 length_km 或 map.span_km，比例尺长度无法校验")

        elif etype == "northarrow" and bbox:
            size = max(bbox[2] - bbox[0], bbox[3] - bbox[1])
            if not 0.8 <= size <= 2.0:
                r.add("FAIL", "R7", eid, f"指北针 {size:.2f}cm 超出 [0.8, 2.0]",
                      "0.8–2.0cm", round(size, 2))

        elif etype == "inset" and bbox:
            area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
            ratio = area / (fw * fh)
            if not 0.08 <= ratio <= 0.15:
                r.add("FAIL", "R8", eid, f"插图占图框面积 {ratio:.1%}，超出 [8%, 15%]",
                      "8–15%", f"{ratio:.1%}")

        elif etype == "symbol":
            size = el.get("size_cm")
            limit = 0.6 if el.get("kind") in ("arrow", "vector") else 0.35
            if isinstance(size, (int, float)) and size > limit:
                r.add("FAIL", "R12", eid, f"符号 {size:g}cm 超过 {limit:g}cm",
                      f"<= {limit:g}cm", size)
            cov = el.get("coverage_frac")
            if isinstance(cov, (int, float)) and cov > 0.05:
                r.add("FAIL", "R12", eid, f"符号覆盖 {cov:.1%} 图框面积，超过 5%",
                      "<= 5%", f"{cov:.1%}")

    # ---- R5 anchors / overlap -------------------------------------------
    inside = [e for e in els if e.get("type") in INSIDE_TYPES and e.get("id") in bboxes]
    seen = {}
    for el in inside:
        anchor = el.get("anchor")
        if anchor in seen:
            r.add("FAIL", "R5", el.get("id"),
                  f"与 {seen[anchor]} 使用同一锚点 {anchor}", "四角互斥", anchor)
        seen[anchor] = el.get("id")
    for i, a in enumerate(inside):
        for b in inside[i + 1:]:
            if intersects(bboxes[a["id"]], bboxes[b["id"]], tol=0.05):
                r.add("FAIL", "R5", a.get("id"),
                      f"与 {b.get('id')} 的包围盒相交", "互不重叠",
                      [round(v, 2) for v in bboxes[a["id"]]])

    # ---- R9 inside margins ----------------------------------------------
    for el in inside:
        x0, y0, x1, y1 = bboxes[el["id"]]
        if not intersects((x0, y0, x1, y1), (0.0, 0.0, fw, fh), tol=0.05):
            # 整块在框外：不查边距，只查不能压框/贴框
            gap = rect_gap((x0, y0, x1, y1), (0.0, 0.0, fw, fh))
            if gap < 0.2 - 1e-9:
                r.add("FAIL", "R9", el["id"],
                      f"框外元素贴框/压框：间隙 {gap:.2f}cm", ">= 0.20cm", round(gap, 2))
            continue
        bad = []
        if x0 < margin - 1e-9:
            bad.append(f"左边距 {x0:.2f}cm")
        if x1 > fw - margin + 1e-9:
            bad.append(f"右边距 {fw - x1:.2f}cm")
        if y0 < margin - 1e-9:
            bad.append(f"下边距 {y0:.2f}cm")
        if y1 > fh - margin + 1e-9:
            bad.append(f"上边距 {fh - y1:.2f}cm")
        if bad:
            r.add("FAIL", "R9", el["id"],
                  "元素贴框/出框：" + "，".join(bad), f"各边 >= {margin:.2f}cm")

    # ---- R7 oblique projection ------------------------------------------
    if m.get("oblique") and not any(e.get("type") == "northarrow" for e in els):
        r.add("FAIL", "R7", None, "斜轴/极射投影必须有指北针", "northarrow.on = true", None)

    # ---- R13 occupancy ---------------------------------------------------
    grid = layout.get("grid") or []
    blank = {tuple(c) for c in layout.get("blank_cells", [])}
    if grid and blank:
        nr, nc = grid
        for el in els:
            cells = {tuple(c) for c in el.get("cells", [])}
            if not cells:
                continue
            for cell in cells:
                if not (0 <= cell[0] < nr and 0 <= cell[1] < nc):
                    r.add("FAIL", "R13", el.get("id"),
                          f"占用格 {list(cell)} 超出 {nr}x{nc} 网格", "网格内", list(cell))
                elif cell not in blank:
                    r.add("FAIL", "R13", el.get("id"),
                          f"占用格 {list(cell)} 不属于声明的空白区", "subset of blank_cells",
                          list(cell))

    # ---- R14 CPT semantics ----------------------------------------------
    bars = [e for e in els if e.get("type") == "colorbar"]
    def cpt_key(v):
        if isinstance(v, dict):
            return f"{v.get('base', 'geo')}:{v.get('range')}"
        return v

    cpts = {cpt_key(e.get("cpt")) for e in bars if e.get("cpt")}
    if len(cpts) > 2:
        r.add("FAIL", "R14", None, f"图中 {len(cpts)} 个不同 CPT", "<= 2", sorted(cpts))
    if (m.get("color_layers") or 0) > 0 and not bars:
        r.add("FAIL", "R14", None, "有颜色映射图层却没有色标", "至少 1 个 colorbar", 0)

    return r


def print_report(r, plan_path):
    items = r.items
    print(f"preflight: {plan_path}")
    if not items:
        print("  no issues")
    for it in items:
        tag = f"[{it['level']:4s}] {it['rule']:4s}"
        who = f" {it['element']}:" if it["element"] else ""
        print(f"  {tag}{who} {it['message']}")
        if it.get("expected") is not None:
            print(f"        expected: {it['expected']}   observed: {it['observed']}")
    print(f"  -> {len(r.fails())} FAIL, {len(r.warns())} WARN")
    return 0 if not r.fails() else 1


def main():
    ap = argparse.ArgumentParser(description="Pre-render arithmetic checks for plan.json")
    ap.add_argument("plan", help="path to plan.json")
    ap.add_argument("--json", dest="json_out", help="write structured report here")
    ap.add_argument("--strict", action="store_true", help="treat WARN as failure")
    args = ap.parse_args()

    plan = json.loads(Path(args.plan).read_text())
    r = run(plan)
    code = print_report(r, args.plan)
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(
            {"plan": str(args.plan), "fail": len(r.fails()), "warn": len(r.warns()),
             "items": r.items}, ensure_ascii=False, indent=2))
    if args.strict and r.warns():
        code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())