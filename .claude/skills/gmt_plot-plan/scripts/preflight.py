#!/usr/bin/env python3
"""Pre-render arithmetic checks for a GMT plan.json.

Runs before any rendering: reads plan.json, applies R1-R30, writes violations.
No GMT, no images, no dependencies. ~1 ms.

    python preflight.py plan.json [--json report.json] [--no-json] [--strict]
                         [--require-review]

The structured report is written to ``preflight.json`` next to the plan by
default.  ``--json PATH`` writes it elsewhere; ``--no-json`` disables it.

Exit code: 0 = no FAIL (WARN allowed), 1 = at least one FAIL.

plan.json 的最小结构（单位：cm / pt）

    {
      "figure": {"width_cm": 17.5, "media": "auto", "page_margin_cm": 1.5,
                 "dpi": 600, "base_font_pt": 8, "title_pt": 10,
                 "panel_label_pt": 10.4, "panel_label_bold": true,
                 "font_sizes": [11, 12]},
      "map": {"region": [105,125,3,25], "projection": "M15c",
              "frame_cm": [15.0, 13.6], "span_km": 2200,
              "oblique": false, "color_layers": 1},
      # 3D 透视图用 "perspective": [az, el] 代替 frame_cm
      "layout": {"grid": [4,4], "blank_cells": [[0,3],[1,3]],
                 "panels": {"rows": 1, "cols": 1, "gap_cm": [0.2, 0.2]}},
      "render_mode": "structured",   # structured | handwritten | template
      "elements": [
        {"id":"colorbar_main","type":"colorbar","on":true,"cpt":"geo",
         "label":"Elevation (m)","anchor":"MR","offset_cm":[0.8,0],
         "size_cm":[0.3,10.5]},
        {"id":"legend_events","type":"legend","on":true,"anchor":"TR",
         "offset_cm":[-0.4,-0.4],"size_cm":[4.0,3.0],"cells":[[0,3],[1,3]]},
        {"id":"scalebar","type":"scalebar","on":true,"anchor":"BL",
         "offset_cm":[0.6,0.6],"size_cm":[4.0,0.4],"length_km":600,"unit":true},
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

Severity policy（这是契约检查器，不是美术指导）
  FAIL  输出会错/不可用，或 plan 明确声明的契约被违反。
  WARN  期刊/版式惯例；--strict 时才升为失败。

规则（阈值以本脚本为唯一真源；references/layout-guide.md 的同一组区间由
维护者的文档检查会对照本脚本的实际行为核对）
  R1  色标长边 = 图框/总版面宽高 × 0.60~0.80             [WARN]
  R2  色标短边（厚度）0.25~0.45 cm                       [WARN]
  R3  色标与图框净距推荐 >= 0.5cm；压框仍由 R9 判 FAIL
  R4  图例必须放得下（FAIL）；宽 3.0~5.0cm、高 <= 30% 图框高 [WARN]
  R5  无关系的元素不得 bbox 相交（FAIL）；同锚点 [WARN]；
      有 relations 声明的相贴/同锚点允许
  R6  比例尺 length_km 需配 unit=true；长度 = 图幅跨度 × 0.25~0.35，
      且为 1/2/5 × 10^n                                    [WARN]
  R7  指北针 0.8~2.0 cm [WARN]；斜轴/极射投影必须开 [FAIL]
  R8  插图面积 = 图框面积 × 0.08~0.15                   [WARN]
  R9  元素越出图框/压框 FAIL；框内推荐边距 [WARN]；框外元素不得贴框
  R10 字号 base ∈ [6.5,10] pt 且 base/图宽 ∈ [0.40,0.80] pt/cm [WARN]
  R11 标题 1.2~1.4×base；面板标签 >= 1.3×base 且加粗      [WARN]
  R12 点/方块符号 <= 0.35 cm，箭头 <= 0.6 cm，覆盖 <= 5%   [WARN]
  R13 元素占用格必须落在空白格里                          [FAIL]
  R14 每个色标必须有标签；有颜色映射图层必须有色标       [FAIL]
  R15 页面只能是 auto/A4/letter；auto 的 page_margin_cm ∈ [0.2, 3] [FAIL]
  R16 含中文文本时必须声明 figure.cjk_ready=true 和 figure.cjk_font [FAIL]
  R17 raw 图层不可几何测量（WARN；必须在 route.fallbacks 留痕，稳定后应补
      结构化分支）
  R18 relations 结构合法；元素存在且 a 排在 b 之后；
      尺寸可算时校验 gap/对齐（图例高度自适应时留到 measure G6）
  R19 acceptance 只能引用已实现的 check（relation / containment / visual），
      且引用的 relation/元素必须存在；visual 条目必须有 text/description
  R20 plan 必须声明 render_mode（structured/handwritten/template）；
      structured 至少要有 layers 或 elements；handwritten/template 必须有
      合法 map.frame_cm（3D 可改用 map.perspective），并给出 layers/elements/
      layout.grid/layout.panels/acceptance 之一，避免“只有一段说明文字”的空
      计划；layout.panels 的 rows/cols/gap_cm 也在这里校验；
      未知元素类型、非法 element.panel/shared、空 legend items、合并地名摘要、
      panel_label 缺 text/offset_cm 或锚点非法 WARN；未知顶层字段 WARN（--strict 升级）
  R21 投影与范围的先验规则（全球/半球/极区/高纬/斜向）；全部 WARN，
      只有 projection 解析不出投影代码才 FAIL；map.projection_note 可豁免
      （规则与来源见 references/projection-guide.md）
  R22 发散色标（seis/polar）的 range 应跨 0 且近似对称       [WARN]
      spec 里写 note 可豁免（规则见 references/cpt-guide.md）
  R23 对数轴（-JX..l）要求对应 region 下界 > 0              [WARN]
      （判断条件见 references/xy-axes-guide.md）
  R24 声明了 layout.panels 或斜轴投影却不用 structured 时 WARN
      （structured 已支持多面板/共享标题/Oa 原生框）；斜轴 native
      不支持的图层/scalebar/inset WARN
  R25 声明 color_layers 或色标元素却没有 grdimage/grdview 图层 WARN
      （防止“只有图框和色标”的空图）
  R26 figure.title/subtitle 必须是非空字符串、title_gap_cm 非负；
      figure.gmt_config 必须是 {大写参数名: 字符串/数字/布尔}，
      用于页面级共享标题和斜轴注记等 GMT 配置覆盖
  R27 route.pattern/reference/fallbacks 契约：模板/手写和 raw 例外必须
      记录原因、缺失能力和可解析参考；缺失 route 先 WARN，finalize 必 FAIL
  R28 CPT schema：base/range/continuous/reverse 与本地 CPT 文件           [FAIL]
  R29 legend schema：items、text/symbol/fill/pen、正尺寸/间距              [FAIL]
  R30 frame schema：frame 类型、空项、裸 t 标题（应写 +t）                [FAIL]
  R31 本地数据门：本地文件必须存在、非空，表格前两列必须是数值坐标
      （零 GMT 依赖；--no-data-check 可跳过）；--domain 再跑 G8 域/NaN/CPT
      审计（依赖 GMT，结果为 WARN；文件缺失由 R31 直接 FAIL）
  REVIEW （仅 --require-review）plan_review.json 必须是 confirmed，且风险签名
      与当前计划一致；普通自动评测不加该参数
"""
import argparse
import importlib.util
import json
import math
import re
import subprocess
import sys
from pathlib import Path

INSIDE_TYPES = {"legend", "scalebar", "northarrow", "inset"}
TEXT_KEYS = {"frame", "label", "text", "title", "subtitle", "caption"}
CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]")

# R20: the plan is a machine-readable contract, not a prose note.  A
# hand-written or templated figure still has to declare its page/frame and at
# least one layout contract; only the drawing path changes.
RENDER_MODES = {"structured", "handwritten", "template"}
PLAN_KEYS = {
    "case", "note", "description", "meta", "render_mode", "route",
    "figure", "map", "layout", "layers", "elements", "relations", "acceptance",
}

SKILLS_ROOT = Path(__file__).resolve().parents[2]
PATTERN_REGISTRY = (SKILLS_ROOT / "gmt_plot-plan" / "references"
                    / "pattern-catalog.json")


# Sub-trees that record intent/evidence rather than drawn text.  ``acceptance``
# carries a free-form ``text`` description that never reaches GMT, so it must
# not trip the CJK rule.
PROSE_KEYS = {"acceptance", "route", "meta", "note", "notes", "description"}


def text_values(obj, key=None):
    """Yield (key, string) for fields that end up as GMT text.

    Prose fields such as note/_demo are deliberately not in TEXT_KEYS: a
    Chinese explanation in the plan is fine, Chinese drawn on the map is not
    unless CJK support was declared.
    """
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in PROSE_KEYS:
                continue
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
# Element types a human can reasonably write in a hand/template plan.  All but
# ``frame`` are implemented by the structured renderer; a ``frame`` element is
# hand/template-only and is called out as such.
KNOWN_ELEMENT_TYPES = {"colorbar", "legend", "scalebar", "northarrow",
                       "inset", "text", "panel_label", "frame"}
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


def layout_extent(layout, fw, fh):
    """Total width/height of a declared panel grid (cm).

    A shared horizontal colorbar under a 2x2 layout spans the grid, not one
    7 cm panel; R1 needs the former denominator.
    """
    panels = (layout or {}).get("panels") if isinstance(layout, dict) else None
    if not isinstance(panels, dict) or not fw or not fh:
        return None
    rows, cols = panels.get("rows"), panels.get("cols")
    if not isinstance(rows, int) or not isinstance(cols, int) or rows < 1 or cols < 1:
        return None
    gap = panels.get("gap_cm", 0.0)
    gx, gy = ((float(gap), float(gap)) if isinstance(gap, (int, float))
              else (float(gap[0]), float(gap[1])))
    return (cols * float(fw) + (cols - 1) * gx,
            rows * float(fh) + (rows - 1) * gy)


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


# ---------------------------------------------------------------- relations
REL_TYPES = {"stacked", "aligned"}
REL_SIDES = {"above", "below", "left", "right"}
REL_ALIGN = {"L", "C", "R", "T", "M", "B"}


def relation_id(rel, i):
    return rel.get("id") or f"rel{i}"


def gap_range(rel):
    """Return (min, max, tolerance) in cm.  A scalar gap is a target ± tol."""
    tol = float(rel.get("tolerance_cm", 0.15))
    gap = rel.get("gap_cm", 0.0)
    if isinstance(gap, (int, float)):
        return float(gap) - tol, float(gap) + tol, tol
    if isinstance(gap, (list, tuple)) and len(gap) == 2:
        return float(gap[0]), float(gap[1]), tol
    return None, None, tol


def relation_gap(a, b, side):
    """Gap in cm between bbox a and bbox b; positive = separated."""
    if side == "above":
        return a[1] - b[3]
    if side == "below":
        return b[1] - a[3]
    if side == "left":
        return b[0] - a[2]
    return a[0] - b[2]              # right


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


def validate_relations(plan, enabled_ids, order, frame):
    """R18: schema + ordering + arithmetic where sizes are trustworthy."""
    r = Report()
    relations = plan.get("relations", [])
    if relations is None:
        relations = []
    if not isinstance(relations, list):
        r.add("FAIL", "R18", None, "plan.relations 必须是列表", "[]", type(relations).__name__)
        return r
    fw, fh = frame if frame else (None, None)
    seen_ids = set()
    for i, rel in enumerate(relations):
        rid = relation_id(rel, i)
        if rid in seen_ids:
            r.add("FAIL", "R18", rid, "relation id 重复", "唯一 id", rid)
        seen_ids.add(rid)
        if not isinstance(rel, dict):
            r.add("FAIL", "R18", rid, "relation 必须是对象", "dict", type(rel).__name__)
            continue
        kind = rel.get("type", "stacked")
        a, b = rel.get("a"), rel.get("b")
        if kind not in REL_TYPES:
            r.add("FAIL", "R18", rid, f"未知 relation.type={kind!r}",
                  " / ".join(sorted(REL_TYPES)), kind)
            continue
        if not a or not b:
            r.add("FAIL", "R18", rid, "relation 缺少 a 或 b", "元素 id", None)
            continue
        if a == b:
            r.add("FAIL", "R18", rid, "relation.a 与 relation.b 相同", "两个不同元素", a)
            continue
        missing = [x for x in (a, b) if x not in enabled_ids]
        if missing:
            r.add("FAIL", "R18", rid, f"relation 引用未启用/不存在的元素 {missing}",
                  "elements 中 on=true 的 id", missing)
            continue
        if kind == "stacked":
            side = rel.get("side")
            if side not in REL_SIDES:
                r.add("FAIL", "R18", rid, f"stacked 需要 side ∈ {sorted(REL_SIDES)}",
                      "above/below/left/right", side)
                continue
            lo, hi, _ = gap_range(rel)
            if lo is None:
                r.add("FAIL", "R18", rid, "gap_cm 必须是数字或 [min,max]", "0 或 [0,0.15]",
                      rel.get("gap_cm"))
                continue
        else:
            lo = hi = None
        align = rel.get("align")
        if align and align not in REL_ALIGN:
            r.add("FAIL", "R18", rid, f"未知 align={align!r}", "L/C/R/T/M/B", align)
            continue
        # a must be drawn after b for renderer-side placement.
        ia = order.index(a) if a in order else -1
        ib = order.index(b) if b in order else -1
        if ia < ib:
            r.add("FAIL", "R18", rid, f"{a} 必须排在 {b} 之后（渲染时才能量到 b 的 bbox）",
                  "elements 顺序 b -> a", [b, a])
            continue
    return r


def validate_acceptance(plan, relations, enabled_ids):
    """R19: acceptance items must point at a check the verifier implements."""
    r = Report()
    items = plan.get("acceptance", [])
    if items is None:
        items = []
    if not isinstance(items, list):
        r.add("FAIL", "R19", None, "plan.acceptance 必须是列表", "[]", type(items).__name__)
        return r
    rel_ids = {relation_id(rel, i) for i, rel in enumerate(relations or [])}
    seen = set()
    for i, item in enumerate(items):
        aid = item.get("id") or f"A{i}"
        if aid in seen:
            r.add("FAIL", "R19", aid, "acceptance id 重复", "唯一 id", aid)
        seen.add(aid)
        check = item.get("check") or {}
        ctype = check.get("type")
        if ctype == "relation":
            ref = check.get("ref")
            if ref not in rel_ids:
                r.add("FAIL", "R19", aid, f"acceptance 引用了不存在的 relation {ref!r}",
                      sorted(rel_ids), ref)
        elif ctype == "containment":
            missing = [x for x in check.get("elements", []) if x not in enabled_ids]
            if missing:
                r.add("FAIL", "R19", aid, f"containment 引用未启用/不存在的元素 {missing}",
                      "on=true 的 element id", missing)
        elif ctype == "visual":
            # Geometric verifiers cannot judge a viewpoint or a texture.  The
            # item is still a contract: visual_check.json must close it out.
            if not (item.get("text") or item.get("description")):
                r.add("FAIL", "R19", aid, "visual acceptance 缺少 text/description",
                      "一句可判读的验收描述", None)
        else:
            r.add("FAIL", "R19", aid, f"未知 acceptance.check.type={ctype!r}",
                  "relation / containment / visual", ctype)
    return r


def fix_acceptance(plan):
    """Coerce acceptance entries into the R19 schema, in place.

    Only repairs structure, never intent: an item that cannot be tied to a
    real relation/containment is kept as a ``visual`` item when it carries a
    text description, and dropped otherwise.  Returns human-readable changes;
    safe to run repeatedly.
    """
    items = plan.get("acceptance")
    if items is None:
        return []
    if not isinstance(items, list):
        plan["acceptance"] = []
        return ["acceptance 不是数组，已重置为 []"]
    relations = plan.get("relations")
    relations = relations if isinstance(relations, list) else []
    rel_ids = {relation_id(rel, i) for i, rel in enumerate(relations)}
    enabled = {e.get("id") for e in plan.get("elements") or []
               if isinstance(e, dict) and e.get("on", True)}
    changes = []
    out = []
    seen = set()
    for i, raw in enumerate(items):
        if not isinstance(raw, dict):
            changes.append(f"[{i}] 不是对象，已删除")
            continue
        item = dict(raw)
        aid = item.get("id") or f"A{i}"
        if aid in seen:
            fresh = f"{aid}_{i}"
            changes.append(f"{aid} id 重复，重命名为 {fresh}")
            aid = fresh
        item["id"] = aid
        seen.add(aid)
        check = item.get("check")
        ctype = check.get("type") if isinstance(check, dict) else None
        text = item.get("text") or item.get("description")
        if not isinstance(check, dict) or ctype not in ("relation", "containment", "visual"):
            if text:
                item["check"] = {"type": "visual"}
                changes.append(f"{aid}: check.type={ctype!r} → visual（保留 text）")
            else:
                changes.append(f"{aid}: 无有效 check.type 且无 text，已删除")
                continue
        elif ctype == "relation" and check.get("ref") not in rel_ids:
            if text:
                item["check"] = {"type": "visual"}
                changes.append(f"{aid}: relation {check.get('ref')!r} 不存在 → visual")
            else:
                changes.append(f"{aid}: relation {check.get('ref')!r} 不存在且无 text，已删除")
                continue
        elif ctype == "containment":
            refs = check.get("elements")
            refs = refs if isinstance(refs, list) else []
            kept = [x for x in refs if x in enabled]
            if not kept:
                if text:
                    item["check"] = {"type": "visual"}
                    changes.append(f"{aid}: containment 引用的元素都未启用 → visual")
                else:
                    changes.append(f"{aid}: containment 引用的元素都未启用且无 text，已删除")
                    continue
            elif kept != refs:
                check["elements"] = kept
                dropped = sorted(set(map(str, refs)) - set(map(str, kept)))
                changes.append(f"{aid}: containment 过滤未启用元素 {dropped}")
        elif ctype == "visual" and not text:
            changes.append(f"{aid}: visual 缺 text/description，已删除")
            continue
        out.append(item)
    if out != items:
        plan["acceptance"] = out
    return changes


def check_relation_geometry(relations, bboxes, enabled, r):
    """R18 arithmetic for relations whose bboxes are explicit estimates."""
    by_id = {e.get("id"): e for e in enabled}
    for i, rel in enumerate(relations or []):
        rid = relation_id(rel, i)
        a, b = rel.get("a"), rel.get("b")
        if a not in bboxes or b not in bboxes:
            continue
        kind = rel.get("type", "stacked")
        align = rel.get("align")
        tol = float(rel.get("tolerance_cm", 0.15))
        if align:
            delta = relation_align_delta(bboxes[a], bboxes[b], align)
            if delta is not None and abs(delta) > tol:
                r.add("WARN", "R18", rid,
                      f"{a} 与 {b} 的 {align} 对齐偏差 {delta:+.2f}cm（尺寸为估算值）",
                      f"|Δ| <= {tol:.2f}cm", round(delta, 2))
        if kind != "stacked":
            continue
        side = rel.get("side")
        # Legend height is GMT's, not the plan's; a pre-render FAIL would be
        # a guess.  Leave vertical stacking to measure.py G6.
        if side in ("above", "below") and (
                by_id.get(a, {}).get("type") == "legend"
                or by_id.get(b, {}).get("type") == "legend"):
            continue
        gap = relation_gap(bboxes[a], bboxes[b], side)
        lo, hi, _ = gap_range(rel)
        if lo is None:
            continue
        if not (lo - 1e-6 <= gap <= hi + 1e-6):
            r.add("WARN", "R18", rid,
                  f"{a} 在 {b} 的 {side} 侧，间隙 {gap:.2f}cm（尺寸为估算值）",
                  f"{lo:.2f}–{hi:.2f}cm", round(gap, 2))


OBLIQUE_RE = re.compile(r"^\s*O[aA]")


def _all_layers(plan):
    """Flatten layers, including subplot panel layers."""
    out = []
    for layer in plan.get("layers", []) or []:
        if not isinstance(layer, dict):
            continue
        out.append(layer)
        if layer.get("type") == "subplot":
            for panel in layer.get("panels") or []:
                if isinstance(panel, dict) and isinstance(panel.get("layer"), dict):
                    out.append(panel["layer"])
    return out


def _walk_layers(container):
    """Yield every layer, including subplot and inset element layers."""
    if not isinstance(container, dict):
        return
    for layer in container.get("layers") or []:
        if not isinstance(layer, dict):
            continue
        yield layer
        if layer.get("type") == "subplot":
            for panel in layer.get("panels") or []:
                if isinstance(panel, dict) and isinstance(panel.get("layer"), dict):
                    yield from _walk_layers({"layers": [panel["layer"]]})
    for element in container.get("elements") or []:
        if isinstance(element, dict) and element.get("type") == "inset":
            yield from _walk_layers(element)


def _resolve_local_path(value, plan_dir):
    if not isinstance(value, str) or not plan_dir:
        return None
    if value.startswith(("@", "http://", "https://")):
        return None
    path = Path(value)
    return path if path.is_absolute() else Path(plan_dir) / path


def _looks_like_cpt_path(value):
    return (any(ch.isspace() for ch in value)
            or "/" in value or "\\" in value
            or Path(value).suffix.lower() in {".cpt", ".txt"})


def _validate_cpt_spec(spec, label, plan_dir, r):
    """R28: one CPT name, path, or generated CPT object."""
    if isinstance(spec, str):
        value = spec.strip()
        if not value:
            r.add("FAIL", "R28", label, "CPT 不能为空字符串",
                  "内置名、有效 .cpt 路径或 {base, range}", spec)
            return
        if not _looks_like_cpt_path(value):
            return
        path = _resolve_local_path(value, plan_dir)
        if path is None:
            return
        if not path.exists() or not path.is_file() or path.stat().st_size == 0:
            r.add("FAIL", "R28", label,
                  f"CPT 描述 {value!r} 被当作本地文件，但不存在或为空",
                  f"可读 CPT 文件：{path}", value)
        return
    if not isinstance(spec, dict):
        r.add("FAIL", "R28", label,
              f"CPT 必须是字符串或对象，得到 {type(spec).__name__}",
              "内置名/路径字符串，或 {base, range, continuous, reverse}", spec)
        return

    base = spec.get("base")
    if not isinstance(base, str) or not base.strip():
        r.add("FAIL", "R28", label, "CPT.base 必须是非空字符串",
              "如 'geo' 或本地 .cpt 路径", base)
    else:
        base_value = base.strip()
        path = (_resolve_local_path(base_value, plan_dir)
                if _looks_like_cpt_path(base_value) else None)
        if path is not None and (
                not path.exists() or not path.is_file()
                or path.stat().st_size == 0):
            r.add("FAIL", "R28", label,
                  f"CPT.base 指向的本地文件不存在或为空：{path}",
                  "有效 .cpt 文件", base)

    rng = spec.get("range")
    if (not isinstance(rng, (list, tuple)) or len(rng) not in (2, 3)
            or any(isinstance(v, bool) or not isinstance(v, (int, float))
                   or not math.isfinite(float(v)) for v in rng)):
        r.add("FAIL", "R28", label,
              f"CPT.range 必须是 2 或 3 个有限数值，得到 {rng!r}",
              "[min,max,inc]（continuous=true 时必须给出 inc）", rng)
    else:
        values = [float(v) for v in rng]
        if values[0] >= values[1]:
            r.add("FAIL", "R28", label,
                  f"CPT.range 必须递增，得到 {values}",
                  "min < max", values)
        if len(values) == 3 and values[2] <= 0:
            r.add("FAIL", "R28", label,
                  f"CPT.range 增量必须 > 0，得到 {values[2]:g}",
                  "inc > 0", values[2])

    continuous = spec.get("continuous", True)
    if not isinstance(continuous, bool):
        r.add("FAIL", "R28", label, "CPT.continuous 必须是布尔值",
              True, continuous)
    elif continuous and (not isinstance(rng, (list, tuple)) or len(rng) != 3):
        r.add("FAIL", "R28", label,
              "continuous=true 时 CPT.range 必须是 [min,max,inc]；"
              "两元素 range 会让 GMT 警告 -Z 无效",
              "[min,max,inc]", rng)
    if "reverse" in spec and not isinstance(spec.get("reverse"), bool):
        r.add("FAIL", "R28", label, "CPT.reverse 必须是布尔值",
              False, spec.get("reverse"))


def check_cpt_schema(plan, plan_dir):
    """R28: validate every CPT consumed by the renderer."""
    r = Report()
    for layer in _walk_layers(plan):
        kind = layer.get("type")
        lid = layer.get("id") or kind or "?"
        if kind in {"grdimage", "grdview"} and layer.get("cmap") is not None:
            _validate_cpt_spec(layer["cmap"], lid, plan_dir, r)
        elif kind == "plot3d" and layer.get("cmap") is not None:
            _validate_cpt_spec(layer["cmap"], lid, plan_dir, r)
        elif kind == "categorical":
            if layer.get("cpt") is None:
                r.add("FAIL", "R28", lid,
                      "categorical 图层缺少 cpt", "分类 CPT 路径或对象", None)
            else:
                _validate_cpt_spec(layer["cpt"], lid, plan_dir, r)

    for element in plan.get("elements") or []:
        if (not isinstance(element, dict) or not element.get("on", True)
                or element.get("type") != "colorbar"):
            continue
        if element.get("cpt") is not None:
            _validate_cpt_spec(element["cpt"], element.get("id") or "colorbar",
                               plan_dir, r)
    return r


def check_legend_schema(plan):
    """R29: validate the legend item contract before legend_spec() runs."""
    r = Report()
    for element in plan.get("elements") or []:
        if (not isinstance(element, dict) or not element.get("on", True)
                or element.get("type") != "legend"):
            continue
        eid = element.get("id") or "legend"
        items = element.get("items")
        if not isinstance(items, list) or not items:
            r.add("FAIL", "R29", eid, "legend.items 必须是非空数组",
                  "至少 1 个 {symbol,size_cm,fill,pen,text}", items)
            continue
        for pos, item in enumerate(items, 1):
            label = f"{eid}[{pos}]"
            if not isinstance(item, dict):
                r.add("FAIL", "R29", label, "legend item 必须是对象",
                      "JSON object", type(item).__name__)
                continue
            for key in ("text", "symbol", "fill", "pen"):
                value = item.get(key)
                if not isinstance(value, str) or not value.strip():
                    r.add("FAIL", "R29", label,
                          f"legend item 缺少非空 {key}",
                          f"{key} 为非空字符串", value)
            size = item.get("size_cm")
            if size is not None and (
                    isinstance(size, bool)
                    or not isinstance(size, (int, float))
                    or float(size) <= 0):
                r.add("FAIL", "R29", label, "legend item.size_cm 必须 > 0",
                      "0.25", size)
        for key in ("symbol_gap_cm", "text_gap_cm"):
            value = element.get(key)
            if value is not None and (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or float(value) <= 0):
                r.add("FAIL", "R29", eid, f"legend.{key} 必须 > 0",
                      "0.15 / 0.20", value)
    return r


def _check_frame_value(frame, label, r):
    if isinstance(frame, str):
        values = [frame]
    elif isinstance(frame, list):
        values = frame
    else:
        r.add("FAIL", "R30", label,
              f"frame 必须是字符串或字符串数组，得到 {type(frame).__name__}",
              "'WSne' 或 ['af', 'WSne+tTitle']", frame)
        return
    if not values:
        r.add("FAIL", "R30", label, "frame 不能是空字符串/空数组",
              "至少一个 -B 项", frame)
        return
    for item in values:
        if not isinstance(item, str) or not item.strip():
            r.add("FAIL", "R30", label,
                  f"frame 项必须是非空字符串，得到 {item!r}",
                  "'af' / 'WSne' / '+tTitle'", item)
            continue
        token = item.strip()
        if re.match(r"^t(?:$|\s|[^+])", token):
            r.add("FAIL", "R30", label,
                  f"frame 项 {item!r} 是裸标题；GMT 会把 t... 当成 -B 轴语法",
                  f"+{token}，或并入轴项如 'WSne+{token}'", item)


def check_frame_schema(plan):
    """R30: catch structurally invalid -B values without parsing GMT grammar."""
    r = Report()
    m = plan.get("map") or {}
    if isinstance(m, dict) and m.get("frame") is not None:
        _check_frame_value(m["frame"], "map", r)
    for layer in _walk_layers(plan):
        if layer.get("frame") is not None:
            _check_frame_value(layer["frame"],
                               layer.get("id") or layer.get("type") or "layer", r)
    for element in plan.get("elements") or []:
        if (isinstance(element, dict) and element.get("on", True)
                and element.get("type") == "colorbar"
                and element.get("frame") is not None):
            _check_frame_value(element["frame"],
                               element.get("id") or "colorbar", r)
    return r


ROUTE_FALLBACK_KINDS = {"template", "handwritten", "raw_layer"}


def _load_pattern_registry():
    try:
        data = json.loads(PATTERN_REGISTRY.read_text())
    except Exception:
        return {}
    patterns = data.get("patterns")
    if not isinstance(patterns, list):
        return {}
    out = {}
    for pattern in patterns:
        if not isinstance(pattern, dict) or not pattern.get("id"):
            continue
        refs = []
        for key in ("examples", "references", "templates"):
            refs.extend(str(value) for value in pattern.get(key) or [])
        out[str(pattern["id"])] = {"pattern": pattern, "references": refs}
    return out


def _resolve_skill_reference(value):
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.startswith(("http://", "https://")):
        return None
    path = (SKILLS_ROOT / raw).resolve()
    root = SKILLS_ROOT.resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return None
    return path if path.is_file() else None


def check_plan_route(plan, mode, layers):
    """R27: route and fallback evidence for structured/template/handwritten."""
    r = Report()
    route = plan.get("route")
    raw_layers = [layer for layer in layers if layer.get("type") == "raw"]
    if route is None:
        msg = ("route 未声明；最终交付必须写 route.pattern/reference/fallbacks")
        if mode != "structured" or raw_layers:
            r.add("FAIL", "R27", None, msg,
                  "先查 references/pattern-catalog.json 并用 route.py --show 选路线",
                  mode)
        else:
            r.add("WARN", "R27", None, msg,
                  "先查 references/pattern-catalog.json 并用 route.py --show 选路线",
                  mode)
        return r
    if not isinstance(route, dict):
        r.add("FAIL", "R27", None, "route 必须是对象",
              "JSON object", type(route).__name__)
        return r

    extra = sorted(set(route) - {"pattern", "reference", "fallbacks"})
    if extra:
        r.add("FAIL", "R27", None,
              f"route 含未知字段 {extra}", "pattern/reference/fallbacks", extra)

    registry = _load_pattern_registry()
    pattern_id = route.get("pattern")
    pattern_info = registry.get(str(pattern_id)) if pattern_id else None
    if not pattern_info:
        r.add("FAIL", "R27", None,
              f"route.pattern={pattern_id!r} 未在 pattern-catalog.json 登记",
              "已登记 pattern id", pattern_id)

    reference = route.get("reference")
    if not isinstance(reference, str) or not reference.strip():
        r.add("FAIL", "R27", None, "route.reference 必须是非空字符串",
              "registry 登记过的范例/指南/模板", reference)
    elif _resolve_skill_reference(reference) is None:
        r.add("FAIL", "R27", None,
              f"route.reference 不存在或越出技能目录：{reference}",
              "技能目录内真实文件", reference)
    elif pattern_info and reference not in pattern_info["references"]:
        r.add("FAIL", "R27", None,
              f"route.reference={reference!r} 不属于 pattern {pattern_id!r}",
              "registry 为该 pattern 登记的参考", reference)
    elif (mode == "template" and pattern_info
          and pattern_info["pattern"].get("default_mode") == "template"
          and reference not in (pattern_info["pattern"].get("templates") or [])):
        preferred = (pattern_info["pattern"].get("templates") or [reference])[0]
        r.add("WARN", "R27", None,
              f"模板路线优先把可运行模板写进 route.reference：{preferred}",
              preferred, reference)

    fallbacks = route.get("fallbacks")
    if not isinstance(fallbacks, list):
        r.add("FAIL", "R27", None, "route.fallbacks 必须是数组",
              "JSON array", type(fallbacks).__name__)
        fallbacks = []

    visual_ids = {
        str(item.get("id"))
        for item in plan.get("acceptance") or []
        if isinstance(item, dict)
        and isinstance(item.get("check"), dict)
        and item["check"].get("type") == "visual"
    }
    layer_ids = {str(layer.get("id")) for layer in layers if layer.get("id")}
    covered_raw = set()
    mode_fallback = 0
    for index, fallback in enumerate(fallbacks, 1):
        label = f"fallback[{index}]"
        if not isinstance(fallback, dict):
            r.add("FAIL", "R27", None, f"{label} 必须是对象",
                  "JSON object", type(fallback).__name__)
            continue
        extra = sorted(set(fallback) - {
            "kind", "target", "reason", "missing_capability", "reference",
            "requires_visual",
        })
        if extra:
            r.add("FAIL", "R27", None,
                  f"{label} 含未知字段 {extra}", "标准 fallback 字段", extra)
        kind = fallback.get("kind")
        if kind not in ROUTE_FALLBACK_KINDS:
            r.add("FAIL", "R27", None,
                  f"{label}.kind={kind!r} 非法",
                  "template/handwritten/raw_layer", kind)
        for key in ("reason", "missing_capability", "reference"):
            value = fallback.get(key)
            if not isinstance(value, str) or not value.strip():
                r.add("FAIL", "R27", None,
                      f"{label}.{key} 必须是非空说明",
                      "非空字符串", value)
        ref = fallback.get("reference")
        if isinstance(ref, str) and ref.strip() and _resolve_skill_reference(ref) is None:
            r.add("FAIL", "R27", None,
                  f"{label}.reference 不存在或越出技能目录：{ref}",
                  "技能目录内真实文件", ref)

        if kind in {"template", "handwritten"}:
            mode_fallback += 1
            if kind != mode:
                r.add("FAIL", "R27", None,
                      f"{label}.kind={kind!r} 与 render_mode={mode!r} 不一致",
                      f"kind={mode}", kind)
            if fallback.get("target") not in (None, ""):
                r.add("WARN", "R27", None,
                      f"{label}.target 对整图路线无意义",
                      "template/handwritten 省略 target", fallback.get("target"))
        elif kind == "raw_layer":
            target = str(fallback.get("target") or "")
            if target not in layer_ids:
                r.add("FAIL", "R27", None,
                      f"{label}.target={target!r} 不是已声明图层",
                      sorted(layer_ids), target)
            elif target in covered_raw:
                r.add("FAIL", "R27", None,
                      f"raw 图层 {target!r} 有重复 fallback",
                      "每个 raw 图层恰好 1 条", target)
            else:
                covered_raw.add(target)

        requires_visual = fallback.get("requires_visual") or []
        if not isinstance(requires_visual, list):
            r.add("FAIL", "R27", None,
                  f"{label}.requires_visual 必须是数组", "acceptance id 列表",
                  requires_visual)
        else:
            unknown = sorted(str(v) for v in requires_visual
                             if str(v) not in visual_ids)
            if unknown:
                r.add("FAIL", "R27", None,
                      f"{label}.requires_visual 引用不存在的 visual acceptance：{unknown}",
                      sorted(visual_ids), unknown)

    if mode in {"template", "handwritten"} and mode_fallback == 0:
        r.add("FAIL", "R27", None,
              f"render_mode={mode!r} 但 route.fallbacks 没有匹配说明",
              f"1 条 kind={mode} 的 fallback", fallbacks)
    elif mode in {"template", "handwritten"} and mode_fallback > 1:
        r.add("FAIL", "R27", None,
              f"render_mode={mode!r} 有多条整图 fallback",
              "恰好 1 条", mode_fallback)
    elif mode == "structured" and mode_fallback:
        r.add("FAIL", "R27", None,
              "structured 路线不应声明 template/handwritten 整图 fallback",
              "改用 raw_layer 或 render_mode", mode_fallback)

    raw_ids = {str(layer.get("id")) for layer in raw_layers if layer.get("id")}
    missing_raw = sorted(raw_ids - covered_raw)
    if missing_raw:
        r.add("FAIL", "R27", None,
              f"raw 图层缺少 fallback 留痕：{missing_raw}",
              "每个 raw 图层 1 条 kind=raw_layer", missing_raw)

    if pattern_info and pattern_info["pattern"].get("default_mode") == "structured" \
            and mode != "structured":
        r.add("WARN", "R27", None,
              f"pattern {pattern_id!r} 默认 structured，当前使用 {mode}；"
              "fallback 已留痕，但应确认确有渲染器缺能力",
              "structured；或写清 missing_capability", mode)
    return r


def check_render_route(plan, m, layout, els):
    """R24/R25: route oblique/panel plans to the structured renderer.

    The renderer now supports native oblique rectangles (``-Rwest/south/
    east/north+r`` against ``Oa``), so an oblique plan normally stays
    structured; hand/template routes are only a fallback.  R24 still warns
    when a multi-panel plan bypasses the structured panel layout, and when a
    structured oblique plan carries layer types the renderer cannot draw.
    R25 catches plans that name colour layers but carry no grid layer at all
    (a frame-only figure).
    """
    r = Report()
    mode = plan.get("render_mode", "structured")
    projection = str(m.get("projection") or "")
    oblique = bool(m.get("oblique")) or bool(OBLIQUE_RE.match(projection))
    panels = (layout or {}).get("panels")
    layers = _all_layers(plan)

    if mode != "structured" and isinstance(panels, dict):
        r.add("WARN", "R24", None,
              "layout.panels 已声明，但 render_mode 不是 structured；"
              "结构化渲染器已支持多面板、共享标题(figure.title)、每面板色标/"
              "标签和 Oa 原生框，只有图层/元素表里没有的能力才需手写",
              "render_mode: structured；模板/手写只作兜底", mode)
    elif mode != "structured" and oblique:
        r.add("WARN", "R24", None,
              "斜轴 Oa 已由 structured 原生支持（-R...+r + figure.title/"
              "figure.gmt_config），当前选择 template/handwritten 会绕过测量",
              "render_mode: structured；如确有渲染器缺的能力，在 plan.note 说明",
              mode)

    if oblique and mode == "structured":
        supported = {"grdimage", "coast", "plot", "text", "frame", "raw",
                     "subplot"}
        bad = sorted({layer.get("type") for layer in layers
                      if layer.get("type") not in supported})
        if bad:
            r.add("WARN", "R24", None,
                  f"斜轴 native 模式暂不支持图层 {bad}；"
                  "重采样兜底只支持 grdimage/frame/raw",
                  "先出 grdimage 首图，再按 oblique-mercator.md 处理",
                  ", ".join(map(str, bad)))
        bad_el = sorted({el.get("type") for el in els
                         if el.get("type") in {"scalebar", "inset"}})
        if bad_el:
            r.add("WARN", "R24", None,
                  f"斜轴图里的 {bad_el} 需要手写投影/页面坐标",
                  "先不要用；或在 generate 后手改坐标", ", ".join(bad_el))

    colour_layers = m.get("color_layers")
    grids = [layer for layer in layers
             if layer.get("type") in {"grdimage", "grdview"}]
    if isinstance(colour_layers, int) and colour_layers > 0 and not grids:
        r.add("WARN", "R25", None,
              f"map.color_layers={colour_layers}，但 layers 里没有 grdimage/"
              "grdview；渲染结果只有图框和色标",
              "补上数据图层，或去掉 color_layers", colour_layers)
    if any(el.get("type") == "colorbar" for el in els) and not grids:
        r.add("WARN", "R25", None,
              "plan 有色标元素但没有网格图层；色标会指向不存在的数据",
              "补 grdimage/grdview，或删除色标", 0)
    return r


GMT_CONFIG_KEY = re.compile(r"^[A-Z][A-Z0-9_]*$")


def check_figure_furniture(fig):
    """R26: schema for the shared title and GMT config overrides.

    ``figure.title``/``subtitle`` let structured plans draw page-level text
    without a ``raw`` layer (which was the main reason an oblique two-panel
    plan used to fall back to a hand-written script).  ``figure.gmt_config``
    carries scalar GMT parameters such as ``MAP_ANNOT_OBLIQUE``; the renderer
    emits them inside ``pygmt.config``.
    """
    r = Report()
    for key in ("title", "subtitle"):
        value = fig.get(key)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            r.add("FAIL", "R26", None,
                  f"figure.{key} 必须是非空字符串", "英文/中文标题文本", value)
    if fig.get("subtitle") and not fig.get("title"):
        r.add("WARN", "R26", None,
              "figure.subtitle 有值但 figure.title 为空；副标题会单独出现在页面顶部",
              "同时写 figure.title，或删掉 subtitle", None)
    gap = fig.get("title_gap_cm")
    if gap is not None and (not isinstance(gap, (int, float)) or float(gap) < 0):
        r.add("FAIL", "R26", None,
              f"figure.title_gap_cm={gap!r} 非法", ">= 0 的数值（默认 0.35）", gap)
    sub_pt = fig.get("subtitle_pt")
    if sub_pt is not None and (not isinstance(sub_pt, (int, float))
                               or float(sub_pt) <= 0):
        r.add("FAIL", "R26", None,
              f"figure.subtitle_pt={sub_pt!r} 非法", "正数字号", sub_pt)
    cfg = fig.get("gmt_config")
    if cfg is not None:
        if not isinstance(cfg, dict):
            r.add("FAIL", "R26", None,
                  "figure.gmt_config 必须是对象", '{"MAP_ANNOT_OBLIQUE": "lon_horizontal"}',
                  type(cfg).__name__)
        else:
            for key, value in cfg.items():
                if not isinstance(key, str) or not GMT_CONFIG_KEY.match(key):
                    r.add("FAIL", "R26", None,
                          f"figure.gmt_config 键 {key!r} 非法",
                          "大写 GMT 参数名，如 MAP_ANNOT_OBLIQUE", key)
                elif key == "PS_MEDIA":
                    r.add("FAIL", "R26", None,
                          "figure.gmt_config 不能设置 PS_MEDIA",
                          "页面大小由 figure.media + page_margin_cm 决定", key)
                elif not isinstance(value, (str, int, float, bool)):
                    r.add("FAIL", "R26", None,
                          f"figure.gmt_config[{key!r}] 必须是字符串/数字/布尔",
                          "标量值", type(value).__name__)
    return r


def check_plan_contract(plan, fig, m, layout, els):
    """R20: every route must carry a minimal, executable layout contract.

    The renderer can be bypassed for 3D/composite figures, but a plan that
    only contains prose is not useful downstream: measure.py, finalize.py and
    the acceptance checks all need a frame and a layout footprint.  Keep this
    deliberately permissive about *how* the figure is drawn and strict about
    *whether* the contract exists.
    """
    r = Report()
    mode = plan.get("render_mode", "structured")
    if mode not in RENDER_MODES:
        r.add("FAIL", "R20", None, f"render_mode={mode!r} 不受支持",
              " / ".join(sorted(RENDER_MODES)), mode)
        return r

    unknown = sorted(set(plan) - PLAN_KEYS)
    for key in unknown:
        r.add("WARN", "R20", None,
              f"未知顶层字段 {key!r}；渲染器/测量器不会消费它",
              "只使用已声明字段（见 preflight.py docstring）", key)

    layers = plan.get("layers") or []
    elements = plan.get("elements") or []
    if not isinstance(layers, list):
        layers = []
    if not isinstance(elements, list):
        elements = []

    # Content lint: a plan that is syntactically valid can still be a poor
    # design record.  These are WARNs because the hand/template route may
    # intentionally use a type the structured renderer does not implement.
    panel_cfg = layout.get("panels") if isinstance(layout, dict) else None
    n_panels = 0
    if isinstance(panel_cfg, dict):
        rr, cc = panel_cfg.get("rows"), panel_cfg.get("cols")
        if isinstance(rr, int) and isinstance(cc, int) and rr > 0 and cc > 0:
            n_panels = rr * cc
    for el in elements:
        if not isinstance(el, dict):
            continue
        eid, etype = el.get("id"), el.get("type")
        if etype not in KNOWN_ELEMENT_TYPES:
            r.add("WARN", "R20", eid,
                  f"未知元素类型 {etype!r}；结构化渲染器不会消费",
                  "使用已声明类型；手写/模板路线需自行实现", etype)
        elif etype == "frame" and mode == "structured":
            r.add("WARN", "R20", eid,
                  f"元素类型 {etype} 仅手写/模板路线支持，结构化渲染器未实现",
                  "改用 text/frame 图层，或继续手写", etype)
        if etype == "panel_label":
            if not el.get("text"):
                r.add("WARN", "R20", eid, "panel_label 缺少 text",
                      "例如 \"(a)\"", el.get("text"))
            lab_anchor = str(el.get("anchor") or "TL").upper()
            if (len(lab_anchor) != 2 or lab_anchor[0] not in ANCHOR_FY
                    or lab_anchor[1] not in ANCHOR_FX):
                r.add("WARN", "R20", eid,
                      f"panel_label.anchor={el.get('anchor')!r} 不是合法锚点",
                      "TL/TC/TR/ML/MC/MR/BL/BC/BR", el.get("anchor"))
            if not el.get("offset_cm"):
                r.add("WARN", "R20", eid,
                      "panel_label 未给 offset_cm，标签会贴在图框角上",
                      "往图框内侧收，如 [0.3, -0.3]（+x 右 / +y 上）", None)
        panel = el.get("panel")
        if panel is not None and (not isinstance(panel, int) or panel < 1
                                  or (n_panels and panel > n_panels)):
            r.add("WARN", "R20", eid,
                  f"element.panel={panel!r} 不是有效的 1-based 面板编号",
                  f"1..{n_panels}" if n_panels else "正整数", panel)
        if "shared" in el and not isinstance(el["shared"], bool):
            r.add("WARN", "R20", eid, "element.shared 必须是布尔值",
                  True, el["shared"])
        if etype == "legend" and not el.get("items"):
            r.add("WARN", "R20", eid,
                  "legend 元素没有 items，画不出示例符号",
                  "至少 1 个 item", 0)

    for layer in layers:
        if not isinstance(layer, dict):
            continue
        lid, ltype = layer.get("id"), layer.get("type")
        if ltype == "legend" and not layer.get("items"):
            r.add("WARN", "R20", lid,
                  "legend 图层没有 items，结构化渲染器无法画示例符号",
                  "改用 elements 里的 legend + items", 0)
        if ltype == "text":
            text = layer.get("text")
            if (isinstance(text, str) and " / " in text
                    and layer.get("x") is None and layer.get("y") is None):
                r.add("WARN", "R20", lid,
                      f"text 图层内容 {text!r} 看起来是多个地名合并的摘要，"
                      "不是可定位的单一文本",
                      "拆成多个带 x/y 的 text 图层，或移到 note 字段", text)

    if mode == "structured":
        if not layers and not elements:
            r.add("FAIL", "R20", None,
                  "structured plan 同时缺少 layers 和 elements，无法渲染或测量",
                  "至少 1 个 layer 或 1 个 element", 0)
        return r

    frame = m.get("frame_cm") or []
    frame_ok = (isinstance(frame, (list, tuple)) and len(frame) == 2
                and all(isinstance(v, (int, float)) and v > 0 for v in frame))
    # A perspective view has no rectangular frame to measure; declaring the
    # viewpoint is then the contract instead of frame_cm.
    three_d = bool(m.get("perspective") or m.get("three_d"))
    if not frame_ok and not three_d:
        r.add("FAIL", "R20", None,
              f"render_mode={mode} 需要合法 map.frame_cm",
              "[w_cm, h_cm]（两个正数；3D 可改用 map.perspective）", frame)
    elif frame_ok and three_d:
        r.add("WARN", "R20", None,
              "3D 计划仍声明了 map.frame_cm；measure.py 会跳过矩形图框核对",
              "3D 用 map.perspective，2D 用 map.frame_cm", frame)

    if layout and not isinstance(layout, dict):
        r.add("FAIL", "R20", None, "layout 必须是对象",
              "{\"panels\": {...}}", type(layout).__name__)
        layout = {}
    panels = layout.get("panels")
    grid = layout.get("grid")
    if panels is not None:
        if not isinstance(panels, dict):
            r.add("FAIL", "R20", None, "layout.panels 必须是对象",
                  "{\"rows\":1,\"cols\":1}", type(panels).__name__)
        else:
            for key in ("rows", "cols"):
                value = panels.get(key)
                if not isinstance(value, int) or value < 1:
                    r.add("FAIL", "R20", None,
                          f"layout.panels.{key} 必须是正整数", ">= 1", value)
            gap = panels.get("gap_cm")
            if gap is not None and not (
                    isinstance(gap, (int, float))
                    or (isinstance(gap, (list, tuple)) and len(gap) == 2
                        and all(isinstance(v, (int, float)) for v in gap))):
                r.add("FAIL", "R20", None,
                      "layout.panels.gap_cm 必须是数字或 [dx,dy]",
                      "0.2 或 [0.2,0.2]", gap)

    if not (layers or elements or grid
            or panels or plan.get("acceptance")):
        r.add("FAIL", "R20", None,
              f"render_mode={mode} 的计划只有说明文字，没有可测量的版面契约",
              "layers/elements/layout.grid/layout.panels/acceptance 至少一项", None)
    return r


# ---- R21-R23: design priors ----------------------------------------------
# These encode "which projection/CPT/axis suits this range", not a physical
# contract: every message is a WARN and can be waived by explaining the
# choice in plan.map.projection_note.  The tables behind them live in
# references/projection-guide.md, cpt-guide.md and xy-axes-guide.md, and each
# recommended projection there was rendered with GMT 6.7 before being listed.
PROJ_LABEL = {
    "A": "Lambert 方位等面积", "B": "Albers 等面积圆锥", "C": "Cassini",
    "D": "等距圆锥", "E": "方位等距", "F": "球心", "G": "正交/一般透视",
    "H": "Hammer", "I": "正弦", "J": "Miller", "K": "Eckert",
    "L": "Lambert 等角圆锥", "M": "Mercator", "N": "Robinson",
    "O": "斜轴 Mercator", "P": "极坐标(theta-r)", "Q": "等距圆柱",
    "R": "Winkel Tripel", "S": "立体", "T": "横轴 Mercator", "U": "UTM",
    "V": "van der Grinten", "W": "Mollweide", "X": "笛卡尔",
    "Y": "圆柱等面积", "Poly": "多圆锥", "Cylstere": "圆柱立体",
}
# Families whose distortion is unacceptable at continental/global scale.
CYL_BAD = {"M", "C", "Q", "Y", "T", "U"}
AZIMUTHAL = {"A", "E", "G", "S", "P"}
HIGH_LAT_BAD = {"M", "Q", "Y"}
DIVERGING_CPTS = {"seis", "polar", "vik", "roma", "broc", "cork", "bam"}


def projection_code(projection):
    """Leading GMT -J code, normalised to one token ('N', 'K', 'Poly', ...).

    Accepts the plan form without '-J' ('N12c', 'Oa105/25/45/12c') and the
    command form ('-JM12c').  Returns '' when no alphabetic code is present.
    """
    s = str(projection or "").strip()
    if s.startswith("-J"):
        s = s[2:]
    match = re.match(r"[A-Za-z_]+", s)
    if not match:
        return ""
    token = match.group(0)
    if token.lower().startswith("poly"):
        return "Poly"
    if token.lower().startswith("cyl"):
        return "Cylstere"
    return token[0].upper()


def region_bounds(m):
    """(lon0, lon1, lat0, lat1) from map.region, or None when not numeric."""
    reg = m.get("region")
    if isinstance(reg, str):
        reg = re.split(r"[/,]", reg)
    if not isinstance(reg, (list, tuple)) or len(reg) < 4:
        return None
    try:
        vals = [float(v) for v in reg[:4]]
    except (TypeError, ValueError):
        return None
    return tuple(vals)


def lon_span_deg(lon0, lon1):
    span = lon1 - lon0
    if span < 0:                     # crosses the dateline, e.g. 170/-170
        span += 360.0
    return span


def check_projection_prior(m, r):
    """R21: projection family vs region size/latitude.  WARN-only."""
    if m.get("perspective") or m.get("three_d"):
        return
    projection = m.get("projection")
    if projection is None:
        return
    code = projection_code(projection)
    if not code:
        r.add("FAIL", "R21", None,
              f"map.projection={projection!r} 解析不出 GMT 投影代码",
              "如 'N12c'（Robinson）、'L105/25/20/50/12c'（Lambert）", projection)
        return
    if code in ("X", "P"):           # cartesian / theta-radius: no geography
        return
    if m.get("projection_note"):
        return
    bounds = region_bounds(m)
    if bounds is None:
        return
    lon0, lon1, lat0, lat1 = bounds
    span = lon_span_deg(lon0, lon1)
    is_global = span >= 330.0
    is_hemi = 170.0 <= span < 330.0
    is_polar = (lat0 >= 60.0 or lat1 <= -60.0) and span >= 300.0
    high_lat = max(abs(lat0), abs(lat1)) > 70.0
    name = PROJ_LABEL.get(code, code)

    if is_polar and code not in AZIMUTHAL:
        r.add("WARN", "R21", None,
              f"极区范围用 {name}(-J{code})，不适合绕极覆盖",
              "极区首选 -JS（极射赤平）/ -JG（正交）/ -JE（方位等距）",
              f"lat {lat0:g}..{lat1:g}")
    elif is_global and code in CYL_BAD:
        r.add("WARN", "R21", None,
              f"全球范围用 {name}(-J{code})，高纬面积/形状变形急剧",
              "全球专题首选 -JN/-JW/-JR（Robinson/Mollweide/Winkel Tripel）",
              f"经度跨度 {span:.0f}°")
    elif is_hemi and code in CYL_BAD:
        r.add("WARN", "R21", None,
              f"半球范围用 {name}(-J{code})，边缘变形大",
              "半球优先方位投影 -JE/-JS/-JG，或 -JN/-JW",
              f"经度跨度 {span:.0f}°")
    elif high_lat and code in HIGH_LAT_BAD:
        r.add("WARN", "R21", None,
              f"|lat|>70° 用 {name}(-J{code})，纵向拉伸急剧",
              "改用 -JQ/-JY，或高纬用 -JS/-JE",
              f"lat {lat0:g}..{lat1:g}")

    if m.get("oblique") and code != "O":
        r.add("WARN", "R21", None,
              "map.oblique 已声明，但 projection 不是斜轴 Mercator",
              "斜向构造带用 -JO（如 'Oa105/25/45/12c'）", projection)


def _cpt_spec(spec):
    """(base name, range, note) for a CPT spec written as str or dict.

    ``note`` is the author's waiver: a one-sided range on a diverging CPT can
    be deliberate (e.g. seis for 0-700 km depth), and saying why in the spec
    keeps the R22 advice from firing.
    """
    if isinstance(spec, dict):
        base, rng, note = spec.get("base"), spec.get("range"), spec.get("note")
    else:
        base, rng, note = spec, None, None
    if not isinstance(base, str):
        return None, None, note
    return base.split("/")[-1].lower(), rng, note


def check_cpt_prior(plan, els, r):
    """R22: a diverging CPT must be centred on 0.  WARN-only."""
    specs = []
    for layer in plan.get("layers") or []:
        if not isinstance(layer, dict):
            continue
        for key in ("cmap", "cpt"):
            if layer.get(key) is not None:
                specs.append((layer.get("id"), layer.get(key)))
    for el in els:
        if el.get("type") == "colorbar" and el.get("cpt") is not None:
            specs.append((el.get("id"), el.get("cpt")))
    seen = set()
    for eid, spec in specs:
        base, rng, note = _cpt_spec(spec)
        if base not in DIVERGING_CPTS or note:
            continue
        if not isinstance(rng, (list, tuple)) or len(rng) < 2:
            continue
        try:
            lo, hi = float(rng[0]), float(rng[1])
        except (TypeError, ValueError):
            continue
        key = (base, lo, hi)
        if key in seen:
            continue
        seen.add(key)
        span = hi - lo
        if span <= 0:
            r.add("WARN", "R22", eid,
                  f"{base} 的 range=[{lo:g}, {hi:g}] 不是递增区间",
                  "range=[min, max, step]，min < max", list(rng))
        elif lo >= 0 or hi <= 0:
            lim = max(abs(lo), abs(hi))
            r.add("WARN", "R22", eid,
                  f"{base} 是发散色标，但 range=[{lo:g}, {hi:g}] 不跨 0",
                  f"以 0 为中心，如 [{-lim:g}, {lim:g}]", list(rng))
        elif abs(abs(lo) - abs(hi)) > 0.25 * span:
            r.add("WARN", "R22", eid,
                  f"{base} 是发散色标，但 range 中心偏离 0 "
                  f"（|{lo:g}| vs |{hi:g}|）",
                  "两端绝对值近似相等，中心才是 0", list(rng))


def xy_log_axes(projection):
    """(log_x, log_y) from an -JX spec such as 'X10cl/6c' or 'X5c/3.6cl'."""
    parts = str(projection or "").split("/")
    if not parts or not parts[0].upper().startswith("X"):
        return False, False

    def is_log(part):
        # 'X10cl' / '6cl': the unit letter is followed by the axis modifier.
        return "l" in re.findall(r"[a-z]", part)

    return is_log(parts[0]), len(parts) > 1 and is_log(parts[1])


def check_axes_prior(m, r):
    """R23: a log axis cannot start at 0 or below.  WARN-only."""
    if m.get("perspective") or m.get("three_d"):
        return
    projection = m.get("projection")
    if not projection:
        return
    log_x, log_y = xy_log_axes(projection)
    if not (log_x or log_y):
        return
    bounds = region_bounds(m)
    if bounds is None:
        return
    x0, _x1, y0, _y1 = bounds
    if log_x and x0 <= 0:
        r.add("WARN", "R23", None,
              f"X 轴为对数（{projection}），但 region 下界 {x0:g} <= 0",
              "对数轴下界必须 > 0（含 0 的数据先平移并注明）", x0)
    if log_y and y0 <= 0:
        r.add("WARN", "R23", None,
              f"Y 轴为对数（{projection}），但 region 下界 {y0:g} <= 0",
              "对数轴下界必须 > 0（含 0 的数据先平移并注明）", y0)


def run(plan, plan_dir=None):
    r = Report()
    # A malformed container should be one clear FAIL, not a traceback: the
    # rest of the checks then run on the empty value.
    for key in ("figure", "map", "layout"):
        value = plan.get(key)
        if value is not None and not isinstance(value, dict):
            r.add("FAIL", "R20", None, f"{key} 必须是对象",
                  "JSON object", type(value).__name__)
    for key in ("layers", "elements", "relations", "acceptance"):
        value = plan.get(key)
        if value is not None and not isinstance(value, list):
            r.add("FAIL", "R20", None, f"{key} 必须是数组",
                  "JSON array", type(value).__name__)

    def as_dict(key):
        value = plan.get(key)
        return value if isinstance(value, dict) else {}

    def as_list(key):
        value = plan.get(key)
        return value if isinstance(value, list) else []

    fig = as_dict("figure")
    m = as_dict("map")
    layout = as_dict("layout")
    els = [e for e in as_list("elements")
           if isinstance(e, dict) and e.get("on", True)]

    # ---- R28-R30: values consumed directly by render_figure.py -----------
    r.items.extend(check_cpt_schema(plan, plan_dir).items)
    r.items.extend(check_legend_schema(plan).items)
    r.items.extend(check_frame_schema(plan).items)

    # ---- R20 plan contract ------------------------------------------------
    r.items.extend(check_plan_contract(plan, fig, m, layout, els).items)

    # ---- R27 route / fallback evidence -----------------------------------
    mode = plan.get("render_mode", "structured")
    r.items.extend(check_plan_route(plan, mode, _all_layers(plan)).items)

    # ---- R24/R25 route + data completeness -------------------------------
    r.items.extend(check_render_route(plan, m, layout, els).items)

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

    # ---- R26 shared title / GMT config ----------------------------------
    r.items.extend(check_figure_furniture(fig).items)

    # ---- R16 CJK preflight ----------------------------------------------
    cjk = sorted({s for k, s in text_values(plan) if CJK_RE.search(s)})
    if cjk:
        if not fig.get("cjk_ready"):
            r.add("FAIL", "R16", None,
                  "plan 含中文图上文字，但未声明 figure.cjk_ready=true；"
                  "GMT 默认不会配置 CJK 字体/编码链，需用户按 "
                  "https://docs.gmt-china.org/latest/chinese/ 自行配置，技能不代配",
                  "figure.cjk_ready=true + cjk_font（或改用英文标签）",
                  f"{len(cjk)} 条中文文本，例：{cjk[0]!r}")
        elif not fig.get("cjk_font"):
            r.add("FAIL", "R16", None, "figure.cjk_ready=true 但缺少 figure.cjk_font",
                  "PSL_custom_fonts.txt 注册名，如 'STSong-Light--UniGB-UTF8-H'", None)

    # ---- R17 raw layers --------------------------------------------------
    # A raw layer is a controlled escape hatch: the code is emitted verbatim
    # and snapshotted, but measure.py has no geometry contract for it.
    for layer in plan.get("layers", []):
        if layer.get("type") == "raw":
            r.add("WARN", "R17", layer.get("id"),
                  "raw 图层按原样输出，不参与几何测量（G3/G4/D1 不检查）",
                  "优先用结构化图层；稳定后补渲染器分支", None)

    # ---- R18/R19 relation + acceptance schema ----------------------------
    enabled_ids = [e.get("id") for e in els]
    order = [e.get("id") for e in as_list("elements")
             if isinstance(e, dict) and e.get("on", True)]
    frame = m.get("frame_cm")
    frame = list(frame) if isinstance(frame, (list, tuple)) else []
    rel_report = validate_relations(plan, enabled_ids, order,
                                    tuple(frame) if len(frame) == 2 else None)
    r.items.extend(rel_report.items)
    r.items.extend(validate_acceptance(plan, plan.get("relations"), enabled_ids).items)

    width = fig.get("width_cm")
    base = fig.get("base_font_pt")
    if len(frame) != 2 or not all(isinstance(v, (int, float)) and v > 0 for v in frame):
        if m.get("perspective") or m.get("three_d"):
            # A perspective view legitimately has no flat frame_cm; G2/D1 are
            # skipped downstream too.  Silently skip the size rules.
            return r
        r.add("WARN", "R0", None,
              "map.frame_cm 未声明或非法，所有依赖图框尺寸的规则（R1-R9,R12）被跳过",
              "map.frame_cm: [w_cm, h_cm]", frame)
        return r
    fw, fh = float(frame[0]), float(frame[1])
    short = min(fw, fh)
    margin = max(0.3, 0.02 * short)
    ann_h = float(base or 8.0) * 0.0353          # pt -> cm, 8pt ≈ 0.28 cm

    # ---- R10 / R11 typography -------------------------------------------
    extra_sizes = fig.get("font_sizes")
    if extra_sizes is not None:
        if (not isinstance(extra_sizes, list)
                or not all(isinstance(v, (int, float)) and v > 0
                           for v in extra_sizes)):
            r.add("FAIL", "R10", None,
                  "figure.font_sizes 必须是正数字号列表",
                  "[8, 10.5, 12]", extra_sizes)
        else:
            extra_sizes = [float(v) for v in extra_sizes]
    if base is None:
        r.add("WARN", "R10", None, "未声明 figure.base_font_pt，字号规则被跳过")
    else:
        base = float(base)
        if not 6.5 <= base <= 10:
            r.add("WARN", "R10", None, f"基础字号 {base:g}pt 超出 [6.5, 10]pt",
                  "6.5–10 pt（版式惯例）", base)
        if width:
            ratio = base / float(width)
            if not 0.40 <= ratio <= 0.80:
                r.add("WARN", "R10", None,
                      f"字号/图宽 = {ratio:.2f} pt/cm，超出 [0.40, 0.80]",
                      "0.40–0.80 pt/cm（8pt/16cm ≈ 0.50）", round(ratio, 2))
        if fig.get("title_pt") is not None:
            tr = float(fig["title_pt"]) / base
            if not 1.2 <= tr <= 1.4:
                r.add("WARN", "R11", None, f"标题/正文 = {tr:.2f}，超出 [1.2, 1.4]",
                      "1.2–1.4×（版式惯例）", round(tr, 2))
        if fig.get("panel_label_pt") is not None:
            pr = float(fig["panel_label_pt"]) / base
            if pr < 1.3:
                r.add("WARN", "R11", None, f"面板标签/正文 = {pr:.2f}，低于 1.3",
                      ">= 1.3×（出版级常用 1.3–1.6×）", round(pr, 2))
            if fig.get("panel_label_bold") is False:
                r.add("WARN", "R11", None, "面板标签未加粗", "加粗", "normal")

    # ---- element geometry ------------------------------------------------
    layout_w, layout_h = layout_extent(layout, fw, fh) or (None, None)
    bboxes = {}
    for el in els:
        ebw, ebh = (layout_w, layout_h) if (el.get("shared") and layout_w) else (fw, fh)
        bbox = element_bbox(el, ebw, ebh)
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
            ref_what = "高" if vertical else "宽"
            # A bar that spans a multi-panel layout is not a single panel's
            # colorbar.  Use the total grid extent when the plan says
            # shared:true, or when the bar is clearly wider/taller than one
            # panel (the old single-frame denominator produced a false 171%
            # for a requested 12 cm bar under two 7 cm panels).
            total_w, total_h = layout_extent(layout, fw, fh) or (None, None)
            total_ref = total_h if vertical else total_w
            if total_ref and (el.get("shared") or long_dim > ref * 1.05):
                ref = total_ref
                ref_what = "总版面高" if vertical else "总版面宽"
            ratio = long_dim / ref
            if not 0.60 <= ratio <= 0.80:
                r.add("WARN", "R1", eid,
                      f"色标长边 {long_dim:.2f}cm = {ref_what}的 {ratio:.0%}",
                      "60–80%（版式惯例）", f"{ratio:.0%}")
            if not 0.25 <= thick <= 0.45:
                r.add("WARN", "R2", eid, f"色标厚度 {thick:.2f}cm 超出 [0.25, 0.45]",
                      "0.30cm（宽图 0.40cm）", round(thick, 2))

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
                r.add("WARN", "R3", eid,
                      f"色标与图框净距 {gap:.2f}cm 小于推荐值 {need:.2f}cm"
                      f"（含标注高 {ann_h:.2f}cm）",
                      f">= {need:.2f}cm（推荐 0.5–1.0）", round(gap, 2))
            elif gap < 0.5:
                r.add("WARN", "R3", eid, f"色标净距 {gap:.2f}cm，低于推荐下限 0.50cm",
                      "0.5–1.0cm", round(gap, 2))

            if not el.get("label"):
                r.add("FAIL", "R14", eid, "色标缺少 label（单位/物理量）", "非空字符串", None)

        elif etype == "legend" and bbox:
            w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
            # Hard contract: the legend must fit in the usable frame area.
            avail_w, avail_h = fw - 2 * margin, fh - 2 * margin
            if w > avail_w + 1e-6 or h > avail_h + 1e-6:
                r.add("FAIL", "R4", eid,
                      f"图例 {w:.2f}x{h:.2f}cm 超过图框可用区 {avail_w:.2f}x{avail_h:.2f}cm",
                      f"<= {avail_w:.2f} x {avail_h:.2f}cm", [round(w, 2), round(h, 2)])
            # Style only: a user may deliberately choose a 10.5cm legend.
            if not 3.0 <= w <= 5.0:
                r.add("WARN", "R4", eid, f"图例宽 {w:.2f}cm 不在 3.0–5.0cm",
                      "3.0–5.0cm（版式惯例）", round(w, 2))
            if h > 0.30 * fh:
                r.add("WARN", "R4", eid, f"图例高 {h:.2f}cm 超过图框高 30%",
                      f"<= {0.30 * fh:.2f}cm（版式惯例）", round(h, 2))

        elif etype == "scalebar":
            km, span = el.get("length_km"), m.get("span_km")
            if not el.get("unit", False):
                r.add("WARN", "R6", eid,
                      "比例尺未声明 unit=true；GMT 默认刻度不带单位",
                      "unit=true（生成 -L...+u）", el.get("unit", False))
            if km and span:
                ratio = float(km) / float(span)
                # 0.20–0.40 is the hard range; the 0.25–0.35 sweet spot is a WARN
                # because some spans have no nice number inside it at all
                # (span 2224 km: 500 km = 22%, 1000 km = 45%).
                if not 0.20 <= ratio <= 0.40:
                    r.add("WARN", "R6", eid,
                          f"比例尺 {km}km 占图幅跨度 {span}km 的 {ratio:.0%}",
                          "20–40%（版式惯例）", f"{ratio:.0%}")
                elif not 0.25 <= ratio <= 0.35:
                    r.add("WARN", "R6", eid,
                          f"比例尺 {km}km 占图幅跨度 {span}km 的 {ratio:.0%}，不在 25–35%",
                          "25–35%", f"{ratio:.0%}")
                if not nice_number(float(km)):
                    r.add("WARN", "R6", eid, f"比例尺 {km}km 不是 1/2/5×10^n",
                          "取整到 1/2/5（版式惯例）", km)
            else:
                r.add("WARN", "R6", eid, "缺少 length_km 或 map.span_km，比例尺长度无法校验")

        elif etype == "northarrow" and bbox:
            size = max(bbox[2] - bbox[0], bbox[3] - bbox[1])
            if not 0.8 <= size <= 2.0:
                r.add("WARN", "R7", eid, f"指北针 {size:.2f}cm 超出 [0.8, 2.0]",
                      "0.8–2.0cm（版式惯例）", round(size, 2))

        elif etype == "inset" and bbox:
            area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
            ratio = area / (fw * fh)
            if not 0.08 <= ratio <= 0.15:
                r.add("WARN", "R8", eid, f"插图占图框面积 {ratio:.1%}，超出 [8%, 15%]",
                      "8–15%（版式惯例）", f"{ratio:.1%}")

        elif etype == "symbol":
            size = el.get("size_cm")
            limit = 0.6 if el.get("kind") in ("arrow", "vector") else 0.35
            if isinstance(size, (int, float)) and size > limit:
                r.add("WARN", "R12", eid, f"符号 {size:g}cm 超过 {limit:g}cm",
                      f"<= {limit:g}cm（版式惯例）", size)
            cov = el.get("coverage_frac")
            if isinstance(cov, (int, float)) and cov > 0.05:
                r.add("WARN", "R12", eid, f"符号覆盖 {cov:.1%} 图框面积，超过 5%",
                      "<= 5%（版式惯例）", f"{cov:.1%}")

    # ---- R5 anchors / overlap -------------------------------------------
    # A declared relation is permission to touch/stack; two unrelated elements
    # overlapping is still a hard error.
    related = {frozenset((rel.get("a"), rel.get("b")))
               for rel in (plan.get("relations") or [])}
    inside = [e for e in els if e.get("type") in INSIDE_TYPES and e.get("id") in bboxes]
    seen = {}
    for el in inside:
        anchor = el.get("anchor")
        if anchor in seen:
            r.add("WARN", "R5", el.get("id"),
                  f"与 {seen[anchor]} 使用同一锚点 {anchor}（若为堆叠请声明 relations）",
                  "不同锚点（版式惯例）", anchor)
        seen[anchor] = el.get("id")
    for i, a in enumerate(inside):
        for b in inside[i + 1:]:
            pair = frozenset((a["id"], b["id"]))
            if pair in related:
                continue
            if intersects(bboxes[a["id"]], bboxes[b["id"]], tol=0.05):
                r.add("FAIL", "R5", a.get("id"),
                      f"与 {b.get('id')} 的包围盒相交（未声明 relation）", "互不重叠",
                      [round(v, 2) for v in bboxes[a["id"]]])

    # ---- R18 relation arithmetic (explicit sizes only) -------------------
    check_relation_geometry(plan.get("relations") or [], bboxes, els, r)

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
        if x0 < -1e-9 or y0 < -1e-9 or x1 > fw + 1e-9 or y1 > fh + 1e-9:
            r.add("FAIL", "R9", el["id"],
                  f"元素越出图框：bbox=({x0:.2f},{y0:.2f},{x1:.2f},{y1:.2f})",
                  f"0..{fw:.2f} x 0..{fh:.2f}", None)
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
            r.add("WARN", "R9", el["id"],
                  "元素贴近图框：" + "，".join(bad), f"推荐各边 >= {margin:.2f}cm")

    # ---- R7 oblique projection ------------------------------------------
    if m.get("oblique") and not any(e.get("type") == "northarrow" for e in els):
        r.add("FAIL", "R7", None, "斜轴/极射投影必须有指北针", "northarrow.on = true", None)

    # ---- R21 projection / R22 CPT / R23 log axes -------------------------
    check_projection_prior(m, r)
    check_cpt_prior(plan, els, r)
    check_axes_prior(m, r)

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
    # A figure may legitimately compare 3+ CPTs (e.g. original vs several
    # histogram-equalized versions); the old "<=2" style warning was not a
    # contract and produced noise on requested layouts.  R14 keeps only the
    # hard rule: color layers need a colorbar or a categorical legend.
    for el in bars:
        tri = el.get("triangles", False)
        if tri not in (False, True, "b", "f", "both"):
            r.add("FAIL", "R14", el.get("id"),
                  "colorbar.triangles 只能是 false/true/'b'/'f'",
                  "false|true|'b'|'f'", tri)
    has_legend_key = any(e.get("type") == "legend" and e.get("items") for e in els)
    if (m.get("color_layers") or 0) > 0 and not bars and not has_legend_key:
        r.add("FAIL", "R14", None,
              "有颜色映射图层却没有色标/分类图例",
              "至少 1 个 colorbar，或带 items 的 legend", 0)

    return r


def check_data_gate(plan_path, r, full=False):
    """Apply the local data gate and optionally the GMT domain audit."""
    path = (SKILLS_ROOT / "gmt_plot-verify" / "scripts" / "data_domain.py")
    if not path.exists():
        r.add("WARN", "R31", None, "data_domain.py 缺失，本地数据门未执行",
              "gmt_plot-verify/scripts/data_domain.py", None)
        return None
    try:
        spec = importlib.util.spec_from_file_location("preflight_data_domain", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        local = module.local_preflight(plan_path)
    except Exception as exc:  # noqa: BLE001 - the gate must not hide plan errors
        r.add("WARN", "R31", None, f"本地数据门执行失败：{exc}",
              "可读取的本地数据路径", None)
        return {"local_error": str(exc)}

    for issue in local.get("errors") or []:
        r.add("FAIL", "R31", issue.get("id"),
              issue.get("message") or "本地数据不可用",
              "存在且可读取的本地数据文件", issue.get("value"))
    summary = {
        "local": {
            "layers": len(local.get("layers") or []),
            "errors": len(local.get("errors") or []),
        }
    }
    if full:
        try:
            domain = module.audit(plan_path)
            for warning in domain.get("warnings") or []:
                r.add("WARN", "G8", warning.get("layer"),
                      warning.get("message"), warning.get("expected"),
                      warning.get("observed"))
            summary["domain"] = {
                "layers": len(domain.get("layers") or []),
                "warnings": len(domain.get("warnings") or []),
                "coverage": domain.get("coverage") or [],
            }
        except Exception as exc:  # noqa: BLE001
            r.add("WARN", "G8", None, f"数据域审计执行失败：{exc}",
                  "gmt grdinfo/info/select 可读取", None)
            summary["domain_error"] = str(exc)
    return summary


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
    ap.add_argument("--json", dest="json_out",
                    help="write structured report here (default: <plan-dir>/preflight.json)")
    ap.add_argument("--no-json", action="store_true",
                    help="do not write a structured report")
    ap.add_argument("--strict", action="store_true", help="treat WARN as failure")
    ap.add_argument("--domain", action="store_true",
                    help="also run the GMT data-domain audit (G8 WARN)")
    ap.add_argument("--no-data-check", action="store_true",
                    help="skip the zero-dependency local file/table gate")
    ap.add_argument("--require-review", action="store_true",
                    help="require a current confirmed plan_review.json (manual review gate)")
    ap.add_argument("--fix", action="store_true",
                    help="repair plan.json in place (acceptance schema) before validating")
    args = ap.parse_args()
    if args.json_out and args.no_json:
        ap.error("--json and --no-json are mutually exclusive")

    plan_path = Path(args.plan)
    plan = json.loads(plan_path.read_text())
    if not isinstance(plan, dict):
        raise SystemExit(f"{args.plan}: 顶层必须是 JSON 对象")
    if args.fix:
        changes = fix_acceptance(plan)
        if changes:
            backup = plan_path.with_name(plan_path.name + ".bak")
            if not backup.exists():
                backup.write_text(plan_path.read_text())
            plan_path.write_text(
                json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
            print(f"preflight --fix: {len(changes)} 处修正，已写回 {args.plan}"
                  f"（备份 {backup.name}）")
            for line in changes:
                print(f"  - {line}")
        else:
            print("preflight --fix: acceptance 已符合 R19，无需修改")
    r = run(plan, plan_path.parent)
    data_gate = None
    if not args.no_data_check:
        data_gate = check_data_gate(plan_path, r, full=args.domain)
    if args.require_review:
        review_script = Path(__file__).resolve().with_name("plan_review.py")
        try:
            proc = subprocess.run(
                [sys.executable, str(review_script), "check", str(plan_path),
                 "--require"],
                capture_output=True, text=True,
            )
        except OSError as exc:
            r.add("FAIL", "REVIEW", None,
                  f"无法执行人工确认检查：{exc}",
                  "plan_review.py check --require", None)
        else:
            lines = (proc.stdout + "\n" + proc.stderr).strip().splitlines()
            if proc.returncode:
                r.add("FAIL", "REVIEW", None,
                      lines[-1] if lines else "人工确认未完成",
                      "plan_review.json status=confirmed 且风险签名与当前计划一致",
                      None)
            else:
                print(lines[-1] if lines else "review: 已确认")
    code = print_report(r, args.plan)
    json_out = args.json_out
    if json_out is None and not args.no_json:
        # The pipeline needs a durable artifact, not just stdout.  Writing it
        # next to the plan keeps the contract path deterministic and lets a
        # plain `preflight.py plan.json` satisfy finalize.py.
        json_out = str(plan_path.with_name("preflight.json"))
    if json_out:
        payload = {"plan": str(args.plan), "fail": len(r.fails()),
                   "warn": len(r.warns()), "items": r.items}
        if data_gate is not None:
            payload["data_gate"] = data_gate
        Path(json_out).write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    if args.strict and r.warns():
        code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
