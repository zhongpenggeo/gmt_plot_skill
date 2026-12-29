#!/usr/bin/env python3
"""Render plan.json into a complete, human-readable plan.md.

plan.json is the single source of truth; this script only produces the view.
Never hand-edit plan.md -- edit the json and re-run.

The view is deliberately written as a review document: Chinese explanations
plus GMT/PyGMT parameter names, never a dumped JSON object.  The optional
preflight summary is read from ``preflight.json`` next to the plan; if that
report is missing or stale the view says so instead of pretending it passed.

    python render_plan.py plan.json [--output plan.md] [--preflight PATH]
"""
import argparse
import json
import textwrap
from pathlib import Path


TYPE_LABEL = {
    "colorbar": "色标", "legend": "图例", "scalebar": "比例尺",
    "northarrow": "指北针", "inset": "插图", "symbol": "符号",
    "panel_label": "面板标签", "text": "文本", "title": "标题",
}
LAYER_LABEL = {
    "coast": "海岸线/海陆填充", "meca": "震源机制", "plot": "符号/线",
    "grdimage": "栅格", "histogram": "直方图", "text": "文本", "frame": "图框",
    "subplot": "多面板", "grdview": "三维曲面", "plot3d": "三维符号/柱",
    "categorical": "分类 OGR/GMT", "raw": "raw 图层",
}
MODE_LABEL = {
    "structured": "结构化渲染器", "handwritten": "手写 PyGMT 脚本",
    "template": "模板脚本",
}
FALLBACK_LABEL = {
    "template": "模板脚本", "handwritten": "手写 PyGMT", "raw_layer": "raw 图层",
}
ANCHOR_LABEL = {
    "TL": "左上", "TC": "上中", "TR": "右上",
    "ML": "左中", "MC": "中心", "MR": "右中",
    "BL": "左下", "BC": "下中", "BR": "右下",
}
CHECK_LABEL = {
    "relation": "元素关系", "containment": "图框包含", "visual": "目视验收",
}


def fmt(value, nd=2):
    if isinstance(value, float):
        return f"{value:.{nd}f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return str(value)
    return str(value)


def value_text(value):
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (list, tuple)):
        return "/".join(fmt(v) for v in value)
    return str(value)


def string_list(value):
    """Normalise an optional string-or-list metadata field."""
    if value is None or value == "":
        return []
    values = value if isinstance(value, (list, tuple)) else [value]
    return [str(item).strip() for item in values if str(item).strip()]


def cm_text(value):
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return f"{fmt(value[0])} × {fmt(value[1])} cm"
    if isinstance(value, (list, tuple)):
        return " / ".join(f"{fmt(v)} cm" for v in value)
    if value is None:
        return "-"
    return f"{fmt(value)} cm"


def point_text(value):
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return f"{fmt(value[0])}/{fmt(value[1])} cm"
    return value_text(value)


def region_text(region):
    if isinstance(region, (list, tuple)) and len(region) >= 4:
        return (f"经度 {fmt(region[0])}–{fmt(region[1])}°，"
                f"纬度 {fmt(region[2])}–{fmt(region[3])}°")
    return value_text(region)


def region_param(region):
    if isinstance(region, (list, tuple)) and region:
        return f"region={list(region)!r}；GMT -R{'/'.join(fmt(v) for v in region)}"
    return "-"


def projection_param(projection):
    if not projection:
        return "-"
    return f"projection={projection!r}；GMT -J{projection}"


def frame_param(frame):
    if isinstance(frame, (list, tuple)) and frame:
        return (f"frame={list(frame)!r}；GMT "
                + " ".join(f"-B{item}" for item in frame))
    if frame:
        return f"frame={frame!r}；GMT -B{frame}"
    return "-"


def perspective_param(perspective):
    if isinstance(perspective, (list, tuple)) and len(perspective) == 2:
        return (f"perspective={list(perspective)!r}；GMT "
                f"-E{fmt(perspective[0])}/{fmt(perspective[1])}")
    return value_text(perspective)


def cpt_text(cpt):
    if isinstance(cpt, dict):
        base = cpt.get("base", "?")
        rng = cpt.get("range")
        if isinstance(rng, (list, tuple)) and rng:
            return f"CPT {base}，范围 {'/'.join(fmt(v) for v in rng)}"
        return f"CPT {base}"
    if cpt is None:
        return "-"
    return f"CPT {cpt}"


def cpt_param(cpt):
    if isinstance(cpt, dict):
        return f"cmap={cpt.get('base', '?')!r}"
    if cpt is None:
        return "-"
    return f"cmap={cpt!r}"


def pattern_label(pattern_id):
    """Return the catalog label for a route id, if the catalog is available."""
    registry = Path(__file__).resolve().parent.parent / "references" / "pattern-catalog.json"
    try:
        data = json.loads(registry.read_text())
        for pattern in data.get("patterns", []):
            if isinstance(pattern, dict) and pattern.get("id") == pattern_id:
                return pattern.get("label") or pattern_id
    except (OSError, ValueError):
        pass
    return pattern_id or "未声明"


def panel_children(panel):
    """Return the child layers of a subplot panel (legacy layer/layers)."""
    if not isinstance(panel, dict):
        return []
    value = panel.get("layers")
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    value = panel.get("layer")
    if isinstance(value, dict):
        return [value]
    return []


def layer_summary(layer):
    """One human sentence with the parameters needed to understand a layer."""
    kind = layer.get("type")
    if kind == "coast":
        parts = []
        for key, label in (("shorelines", "海岸线"), ("water", "水体"),
                           ("land", "陆地"), ("borders", "边界"),
                           ("area_thresh", "面积阈值"), ("resolution", "分辨率")):
            if layer.get(key) is not None:
                parts.append(f"{label} {layer[key]}")
        return "；".join(parts) or "使用 GMT 默认海岸线参数"
    if kind == "meca":
        ev = layer.get("event") or layer.get("spec") or {}
        if isinstance(ev, dict):
            loc = (f"{ev.get('longitude')}, {ev.get('latitude')}"
                   f"（{ev.get('depth')} km）" if "longitude" in ev else "-")
            return (f"{layer.get('convention', 'aki')}：strike {ev.get('strike')}°、"
                    f"dip {ev.get('dip')}°、rake {ev.get('rake')}°、"
                    f"M{ev.get('magnitude')}；位置 {loc}；"
                    f"scale={layer.get('scale')}")
        return value_text(ev)
    if kind == "plot":
        return (f"数据 {value_text(layer.get('data'))}；样式 {value_text(layer.get('style', '线'))}；"
                f"填充 {value_text(layer.get('fill'))}；线 {value_text(layer.get('pen'))}")
    if kind == "grdimage":
        return (f"网格 {value_text(layer.get('grid'))}；{cpt_text(layer.get('cmap'))}；"
                f"阴影 {value_text(layer.get('shading'))}")
    if kind == "histogram":
        return (f"数据 {value_text(layer.get('data'))}；分箱 {value_text(layer.get('series'))}；"
                f"类型 {value_text(layer.get('histtype', 0))}（计数）；"
                f"填充 {value_text(layer.get('fill'))}；线 {value_text(layer.get('pen'))}")
    if kind == "text":
        return (f"位置 ({value_text(layer.get('x'))}, {value_text(layer.get('y'))})；"
                f"文字 {layer.get('text', '-')!r}；字体 {value_text(layer.get('font'))}")
    if kind == "frame":
        return f"图框样式 {frame_param(layer.get('frame'))}"
    if kind == "subplot":
        panels = [p for p in layer.get("panels") or [] if isinstance(p, dict)]
        panel_bits = []
        for panel in panels:
            child_ids = [str(x.get("id", "?")) for x in panel_children(panel)]
            panel_bits.append(f"{panel.get('id', '?')}[{', '.join(child_ids) or '空'}]")
        return (f"{layer.get('nrows', '?')} 行 × {layer.get('ncols', '?')} 列；"
                f"面板 {', '.join(panel_bits) or '-'}；"
                f"间隙 {value_text(layer.get('gap_cm', '由 layout.panels 决定'))}")
    if kind in {"grdview", "plot3d"}:
        target = layer.get("grid") or layer.get("data")
        return (f"输入 {value_text(target)}；{cpt_text(layer.get('cmap'))}；"
                f"视角 {perspective_param(layer.get('perspective', '继承 map.perspective'))}；"
                f"zsize {value_text(layer.get('zsize', '继承 map.zsize'))}")
    if kind == "categorical":
        return (f"数据 {value_text(layer.get('data'))}；{cpt_text(layer.get('cpt'))}；"
                f"分类字段 {value_text(layer.get('category_field', '@D'))}；"
                f"渲染 {value_text(layer.get('render', 'native'))}")
    if kind == "raw":
        return layer.get("note") or "原样输出的 PyGMT 代码（不参与几何测量）"
    parts = [f"{key}={value_text(val)}" for key, val in layer.items()
             if key not in {"id", "type"}]
    return "；".join(parts) or "-"


def layer_code(layer):
    """Return a small PyGMT/GMT parameter skeleton for a layer, if useful."""
    kind = layer.get("type")
    region = layer.get("region")
    projection = layer.get("projection")
    common = []
    if region is not None:
        common.append(f"region={region!r}")
    if projection is not None:
        common.append(f"projection={projection!r}")

    if kind == "coast":
        args = [f"{key}={layer[key]!r}" for key in
                ("shorelines", "water", "land", "borders", "area_thresh", "resolution")
                if layer.get(key) is not None]
        args.extend(common)
        return f"fig.coast({', '.join(args)})"
    if kind == "grdimage":
        args = [f"grid={layer.get('grid')!r}"]
        if layer.get("cmap") is not None:
            args.append(cpt_param(layer.get("cmap")))
        if layer.get("shading") is not None:
            args.append(f"shading={layer['shading']!r}")
        args.extend(common)
        return f"fig.grdimage({', '.join(args)})"
    if kind == "plot":
        args = [f"data={layer.get('data')!r}"]
        for key in ("style", "fill", "pen"):
            if layer.get(key) is not None:
                args.append(f"{key}={layer[key]!r}")
        args.extend(common)
        return f"fig.plot({', '.join(args)})"
    if kind == "meca":
        spec = layer.get("event") or layer.get("spec") or "<event>"
        args = [f"spec={spec!r}"]
        for key in ("convention", "scale", "compression_fill", "extension_fill"):
            if layer.get(key) is not None:
                args.append(f"{key}={layer[key]!r}")
        args.extend(common)
        return f"fig.meca({', '.join(args)})"
    if kind == "histogram":
        args = [f"data={layer.get('data')!r}"]
        for key in ("series", "histtype", "fill", "pen", "frame"):
            if layer.get(key) is not None:
                args.append(f"{key}={layer[key]!r}")
        args.extend(common)
        return f"fig.histogram({', '.join(args)})"
    if kind == "text":
        args = [f"x={layer.get('x')!r}", f"y={layer.get('y')!r}",
                f"text={layer.get('text')!r}"]
        for key in ("font", "justify"):
            if layer.get(key) is not None:
                args.append(f"{key}={layer[key]!r}")
        args.extend(common)
        return f"fig.text({', '.join(args)})"
    if kind == "frame":
        args = []
        if region is not None:
            args.append(f"region={region!r}")
        if projection is not None:
            args.append(f"projection={projection!r}")
        if layer.get("frame") is not None:
            args.append(f"frame={layer['frame']!r}")
        return f"fig.basemap({', '.join(args)})"
    if kind == "subplot":
        return (f"fig.subplot(nrows={layer.get('nrows', '?')!r}, "
                f"ncols={layer.get('ncols', '?')!r})  # 面板尺寸由 map.frame_cm 与 gap_cm 决定")
    if kind in {"grdview", "plot3d"}:
        target = layer.get("grid") if kind == "grdview" else layer.get("data")
        key = "grid" if kind == "grdview" else "data"
        args = [f"{key}={target!r}"]
        for arg in ("cmap", "perspective", "zsize", "drape_grid", "shading",
                    "surftype", "style", "fill", "pen", "frame"):
            if layer.get(arg) is not None:
                args.append(f"{arg}={layer[arg]!r}")
        args.extend(common)
        return f"fig.{kind}({', '.join(args)})"
    if kind == "categorical":
        return (f"fig.plot(data={layer.get('data')!r}, {cpt_param(layer.get('cpt'))}) "
                f"# category_field={layer.get('category_field', '@D')!r}, "
                f"render={layer.get('render', 'native')!r}")
    return None


def element_content(el):
    kind = el.get("type")
    if kind == "colorbar":
        return f"{cpt_text(el.get('cpt'))}；标签 {el.get('label', '-')!r}；{value_text(el.get('frame'))}"
    if kind == "legend":
        items = [it for it in el.get("items") or [] if isinstance(it, dict)]
        text = "；".join(f"{it.get('text', '?')}（{it.get('symbol', 'c')}，{it.get('fill', 'black')}）"
                        for it in items)
        return f"{len(items)} 项：{text or '-'}"
    if kind == "scalebar":
        return (f"长度 {value_text(el.get('length_km', el.get('length')))} km；"
                f"unit={value_text(el.get('unit', False))}（true 时生成 +u）；"
                f"fancy={value_text(el.get('fancy', True))}")
    if kind == "northarrow":
        return (f"fancy={value_text(el.get('fancy', 1))}；"
                f"labels={value_text(el.get('labels', False))}")
    if kind == "inset":
        return (f"插图区域 {region_text(el.get('region'))}；投影 {value_text(el.get('projection'))}；"
                f"嵌套图层 {len(el.get('layers') or [])} 个")
    if kind == "text":
        return f"文字 {el.get('text', '-')!r}；字体 {value_text(el.get('font', el.get('font_pt', '默认')))}"
    if kind == "panel_label":
        return f"文字 {el.get('text', '-')!r}；box={value_text(el.get('box', True))}"
    if kind == "symbol":
        return (f"kind={value_text(el.get('kind'))}；size={cm_text(el.get('size_cm'))}；"
                f"coverage={value_text(el.get('coverage_frac'))}")
    if kind == "title":
        return f"文字 {el.get('text', '-')!r}"
    return value_text(el.get("text")) if "text" in el else "-"


def element_params(el):
    params = []
    if el.get("panel") is not None:
        params.append(f"panel={el['panel']}")
    if el.get("shared"):
        params.append("shared=True")
    if el.get("cells"):
        params.append("cells=" + " ".join(f"({c[0]},{c[1]})" for c in el["cells"]))
    if el.get("box") is not None:
        params.append(f"box={value_text(el['box'])}")
    return "；".join(params) or "-"


def relation_lines(relations):
    lines = []
    for rel in relations:
        if not isinstance(rel, dict):
            continue
        side = {"above": "上方", "below": "下方", "left": "左侧",
                "right": "右侧"}.get(rel.get("side", "above"), rel.get("side", "above"))
        gap = rel.get("gap_cm", 0)
        if isinstance(gap, (list, tuple)):
            gap = gap[0] if gap else 0
        lines.append(f"{rel.get('a', '?')} 在 {rel.get('b', '?')} {side}；"
                     f"对齐 {rel.get('align', '自动')}；间距 {fmt(gap)} cm")
    return lines


def check_text(item):
    check = item.get("check") if isinstance(item, dict) else None
    if not isinstance(check, dict):
        return "目视验收"
    label = CHECK_LABEL.get(check.get("type"), check.get("type", "目视验收"))
    if check.get("type") == "relation" and check.get("relation"):
        return f"{label}（{check['relation']}）"
    if check.get("type") == "containment" and check.get("elements"):
        return f"{label}（{', '.join(check['elements'])}）"
    return label


def preflight_view(plan_path, preflight_path=None):
    path = Path(preflight_path) if preflight_path else plan_path.with_name("preflight.json")
    if not path.exists():
        return {"state": "missing", "path": path}
    if path.stat().st_mtime + 1 < plan_path.stat().st_mtime:
        return {"state": "stale", "path": path}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return {"state": "error", "path": path, "error": str(exc)}
    return {"state": "ok", "path": path, "data": data}


def render(plan, preflight=None):
    if not isinstance(plan, dict):
        raise SystemExit("plan.json: 顶层必须是 JSON 对象")
    if preflight is None:
        preflight = {"state": "missing"}

    def as_dict(key):
        value = plan.get(key)
        return value if isinstance(value, dict) else {}

    def as_list(key):
        value = plan.get(key)
        return value if isinstance(value, list) else []

    fig = as_dict("figure")
    m = as_dict("map")
    meta = as_dict("meta")
    layout = as_dict("layout")
    route = as_dict("route")
    layers = [x for x in as_list("layers") if isinstance(x, dict)]
    els = [e for e in as_list("elements") if isinstance(e, dict)]
    relations = [r for r in as_list("relations") if isinstance(r, dict)]
    acceptance = [a for a in as_list("acceptance") if isinstance(a, dict)]
    fallbacks = [f for f in route.get("fallbacks") or [] if isinstance(f, dict)]
    mode = plan.get("render_mode", "structured")
    pattern = route.get("pattern", "未声明")
    out = []

    out.append(f"# 绘图计划：{plan.get('case', 'untitled')}\n")
    if plan.get("note"):
        out.append(f"> {plan['note']}\n")

    # ---- 0. summary -----------------------------------------------------
    out.append("## 0. 方案摘要\n")
    style_refs = string_list(meta.get("style_reference"))
    if style_refs:
        out.append("- 风格/版式参考图：" + "、".join(
            f"`{path}`" for path in style_refs))
        out.append("- 参考图用途：仅对照风格与版式；用户明确的内容与数据需求优先")
        style_notes = string_list(meta.get("style_reference_notes"))
        if style_notes:
            out.append("- 参考图要点：" + "；".join(style_notes))
    out.append(f"- 图型路线：{pattern_label(pattern)}（`{pattern}`）")
    out.append(f"- 渲染方式：{MODE_LABEL.get(mode, mode)}")
    if fallbacks:
        out.append(f"- 例外路线：{len(fallbacks)} 项 fallback，详见第 1 节")
    else:
        out.append("- 例外路线：无")
    out.append(f"- 地图：{region_text(m.get('region'))}；投影 {value_text(m.get('projection'))}")
    frame = m.get("frame_cm")
    if isinstance(frame, (list, tuple)) and len(frame) == 2:
        out.append(f"- 图框：{cm_text(frame)}")
    elif m.get("perspective") or m.get("three_d"):
        out.append(f"- 三维视角：{perspective_param(m.get('perspective'))}")
    if layers:
        out.append("- 数据图层：" + "、".join(
            f"{x.get('id', '-')}（{LAYER_LABEL.get(x.get('type'), x.get('type', '-'))}）"
            for x in layers))
    else:
        out.append("- 数据图层：无（由模板/手写脚本提供）")
    if els:
        out.append("- 版面组件：" + "、".join(
            f"{x.get('id', '-')}（{TYPE_LABEL.get(x.get('type'), x.get('type', '-'))}）"
            for x in els))
    else:
        out.append("- 版面组件：无")
    if acceptance:
        out.append("- 验收项：" + "；".join(
            f"{a.get('id', '?')} {a.get('text', a.get('description', ''))}"
            for a in acceptance))
    else:
        out.append("- 验收项：未声明（建议至少写 1 条目视验收）")
    out.append("")

    # ---- 1. route / fallbacks ------------------------------------------
    out.append("## 1. 路线与例外\n")
    out.append(f"- 图型：{pattern_label(pattern)}（`{pattern}`）")
    out.append(f"- 渲染方式：{MODE_LABEL.get(mode, mode)}")
    out.append(f"- 参考：`{route.get('reference', '未声明')}`")
    if fallbacks:
        out.append("- 需要用户知晓的例外：")
        for index, fallback in enumerate(fallbacks, 1):
            kind = FALLBACK_LABEL.get(fallback.get("kind"), fallback.get("kind", "未知"))
            reason = fallback.get("reason", "未说明原因")
            missing = fallback.get("missing_capability", "未说明缺失能力")
            ref = fallback.get("reference", "-")
            target = fallback.get("target")
            out.append(f"  {index}. {kind}：{reason}；缺少：{missing}；参考：`{ref}`"
                       + (f"；目标：{target}" if target else ""))
            if fallback.get("requires_visual"):
                out.append(f"     需要目视验收：{', '.join(fallback['requires_visual'])}")
    else:
        out.append("- 例外：无；按结构化渲染器执行。")
    out.append("")

    # ---- 2. canvas / map ------------------------------------------------
    out.append("## 2. 画布与地图参数\n")
    out.append("| 项目 | 方案 | GMT/PyGMT 参数 |")
    out.append("|---|---|---|")
    rows = [
        ("页面", f"{value_text(fig.get('media', 'auto'))} / {value_text(fig.get('dpi', '-'))} dpi",
         f"media={fig.get('media', 'auto')!r}；dpi={fig.get('dpi', '-')!r}"),
        ("页边距", cm_text(fig.get("page_margin_cm", 1.5)),
         f"page_margin_cm={fig.get('page_margin_cm', 1.5)!r}"),
        ("地图区域", region_text(m.get("region")), region_param(m.get("region"))),
        ("投影", value_text(m.get("projection")), projection_param(m.get("projection"))),
        ("图框尺寸", cm_text(m.get("frame_cm")), "由投影和区域决定"),
        ("图框样式", value_text(m.get("frame")), frame_param(m.get("frame"))),
        ("三维视角", perspective_param(m.get("perspective")),
         perspective_param(m.get("perspective")) if m.get("perspective") else "-"),
        ("斜轴/极射投影", "是" if m.get("oblique") else "否", "斜轴投影需指北针"),
    ]
    if fig.get("width_cm") is not None:
        rows.insert(0, ("设计画幅宽", f"{fmt(fig['width_cm'])} cm", "渲染器排版宽度"))
    if fig.get("base_font_pt") is not None:
        rows.append(("基础字号", f"{fmt(fig['base_font_pt'])} pt", "渲染器换算为 GMT 字体"))
    if fig.get("title_pt") is not None:
        rows.append(("标题字号", f"{fmt(fig['title_pt'])} pt", "FONT_TITLE 类参数"))
    if fig.get("panel_label_pt") is not None:
        rows.append(("面板标签字号", f"{fmt(fig['panel_label_pt'])} pt", "面板标签字体"))
    if m.get("span_km") is not None:
        rows.append(("图幅跨度", f"{fmt(m['span_km'])} km", "用于比例尺和版式推算"))
    if fig.get("title") or fig.get("subtitle"):
        rows.append(("标题", " / ".join(
            x for x in (fig.get("title"), fig.get("subtitle")) if x), "fig.text / 页面标题"))
    for label, display, param in rows:
        if display == "-" or display is None:
            continue
        out.append(f"| {label} | {display} | {param} |")
    if fig.get("gmt_config"):
        cfg = ", ".join(f"{key}={value!r}" for key, value in fig["gmt_config"].items())
        out.append(f"\nGMT 配置：`pygmt.config({cfg})`")
    if m.get("gmt_config"):
        cfg = ", ".join(f"{key}={value!r}" for key, value in m["gmt_config"].items())
        out.append(f"\n地图配置：`pygmt.config({cfg})`")
    out.append("")

    # ---- 3. layers ------------------------------------------------------
    out.append("## 3. 数据与图层\n")
    if not layers:
        out.append("（本计划没有数据图层；图层由模板或手写脚本实现。）\n")
    else:
        for layer in layers:
            lid = layer.get("id", "-")
            kind = layer.get("type", "-")
            out.append(f"### {lid} — {LAYER_LABEL.get(kind, kind)}\n")
            out.append(f"- 说明：{layer_summary(layer)}")
            if kind == "raw" and layer.get("code"):
                out.append("- raw 代码（不参与几何测量）：")
                out.append("```python")
                out.append(textwrap.dedent(str(layer["code"])).strip())
                out.append("```")
            elif kind == "subplot":
                code = layer_code(layer)
                if code:
                    out.append("- PyGMT 参数摘要：")
                    out.append("```python")
                    out.append(code)
                    out.append("```")
                panels = [p for p in layer.get("panels") or [] if isinstance(p, dict)]
                for panel in panels:
                    children = panel_children(panel)
                    out.append(f"- 面板 {panel.get('id', '?')}：")
                    for child in children:
                        child_code = layer_code(child)
                        out.append(f"  - {child.get('id', '-')}（"
                                   f"{LAYER_LABEL.get(child.get('type'), child.get('type', '-'))}）："
                                   f"{layer_summary(child)}"
                                   + (f"；PyGMT `{child_code}`" if child_code else ""))
            else:
                code = layer_code(layer)
                if code:
                    out.append("- PyGMT 参数摘要：")
                    out.append("```python")
                    out.append(code)
                    out.append("```")
            out.append("")

    # ---- 4. layout / elements ------------------------------------------
    out.append("## 4. 版面与组件\n")
    panels = layout.get("panels")
    if isinstance(panels, dict):
        gap = panels.get("gap_cm", "-")
        gap_text = " / ".join(f"{fmt(v)} cm" for v in gap) if isinstance(gap, (list, tuple)) else f"{fmt(gap)} cm"
        out.append(f"- 面板网格：{panels.get('rows', '?')} 行 × {panels.get('cols', '?')} 列，"
                   f"间隙 {gap_text}")
    grid = layout.get("grid")
    blank = layout.get("blank_cells") or []
    if grid:
        out.append(f"- 页面网格：{grid[0]} × {grid[1]}；空白格："
                   + ("、".join(f"({r},{c})" for r, c in blank) if blank else "未声明"))
    if not panels and not grid:
        out.append("- 面板/页面网格：未声明（单图或模板自行控制）")
    if relations:
        out.append("- 相对位置约束：" + "；".join(relation_lines(relations)))
    else:
        out.append("- 相对位置约束：无")
    out.append("")

    if not els:
        out.append("（无独立的色标、图例、比例尺等组件。）\n")
    else:
        out.append("| id | 类型 | 状态 | 面板/范围 | 位置 | 尺寸 | 内容与参数 |")
        out.append("|---|---|---|---|---|---|---|")
        for el in els:
            anchor = ANCHOR_LABEL.get(str(el.get("anchor", "")).upper(), el.get("anchor", "-"))
            position = anchor
            if el.get("offset_cm") is not None:
                position += f"，偏移 {point_text(el['offset_cm'])}"
            scope = f"面板 {el['panel']}" if el.get("panel") is not None else "全图"
            if el.get("shared"):
                scope += " / 共享"
            out.append(f"| {el.get('id', '-')} | {TYPE_LABEL.get(el.get('type'), el.get('type', '-'))} "
                       f"| {'启用' if el.get('on', True) else '关闭'} | {scope} | {position} "
                       f"| {cm_text(el.get('size_cm'))} | {element_content(el)}；{element_params(el)} |")
        out.append("")

    # ---- 5. acceptance -------------------------------------------------
    out.append("## 5. 验收项\n")
    if not acceptance:
        out.append("（未声明验收项；建议至少写 1 条目视验收。）\n")
    else:
        out.append("| id | 检查方式 | 验收内容 |")
        out.append("|---|---|---|")
        for item in acceptance:
            text = item.get("text") or item.get("description") or "-"
            out.append(f"| {item.get('id', '-')} | {check_text(item)} | {text} |")
        out.append("")

    # ---- 6. preflight ---------------------------------------------------
    out.append("## 6. 校验与风险\n")
    state = preflight.get("state", "missing")
    if state == "missing":
        out.append("- 状态：preflight 尚未运行；确认前必须先执行 `preflight.py plan.json`。")
    elif state == "stale":
        out.append("- 状态：preflight.json 早于当前计划，报告已过期；请重新运行 preflight。")
    elif state == "error":
        out.append(f"- 状态：无法读取 preflight.json（{preflight.get('error', '-')}）。")
    else:
        data = preflight.get("data") or {}
        fail = data.get("fail", 0)
        warn = data.get("warn", 0)
        out.append(f"- 状态：preflight.json 与当前计划同步；{fail} FAIL，{warn} WARN。")
        items = [x for x in data.get("items") or [] if isinstance(x, dict)]
        fails = [x for x in items if x.get("level") == "FAIL"]
        warns = [x for x in items if x.get("level") == "WARN"]
        for item in fails + warns:
            rule = item.get("rule", "-")
            who = f" {item['element']}" if item.get("element") else ""
            out.append(f"  - [{item.get('level', '?')} {rule}]{who} {item.get('message', '-')}")
    out.append("")

    # ---- 7. confirmation ------------------------------------------------
    out.append("## 7. 确认\n")
    out.append("- 以上是完整计划。请选择“同意/确认”，或直接说明要修改的项目。")
    out.append("- 修改会由 Agent 应用到计划源；不要手改本文件。修改后会重新生成并展示完整 plan.md。")
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--output", default="plan.md")
    ap.add_argument("--preflight", default=None,
                    help="preflight report (default: <plan-dir>/preflight.json)")
    args = ap.parse_args()
    plan_path = Path(args.plan)
    plan = json.loads(plan_path.read_text())
    preflight = preflight_view(plan_path, args.preflight)
    text = render(plan, preflight=preflight)
    Path(args.output).write_text(text)
    print(f"wrote {args.output} ({len(text)} bytes)")


if __name__ == "__main__":
    main()
