#!/usr/bin/env python3
"""Render plan.json into a human-readable plan.md.

plan.json is the single source of truth; this script only produces the view.
Never hand-edit plan.md -- edit the json and re-run.

    python render_plan.py plan.json [--output plan.md]
"""
import argparse
import json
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
}


def layer_summary(layer):
    """One line of the parameters a reader needs to reproduce the layer."""
    kind = layer.get("type")
    if kind == "coast":
        parts = [f"{k}={layer[k]}" for k in ("shorelines", "water", "land", "borders")
                 if layer.get(k) is not None]
        return "; ".join(parts) or "-"
    if kind == "meca":
        ev = layer.get("event") or layer.get("spec") or {}
        if isinstance(ev, dict):
            loc = (f"{ev.get('longitude')}, {ev.get('latitude')}"
                   f" ({ev.get('depth')} km)" if "longitude" in ev else "-")
            return (f"{layer.get('convention', 'aki')}: strike {ev.get('strike')}°, "
                    f"dip {ev.get('dip')}°, rake {ev.get('rake')}°, "
                    f"M{ev.get('magnitude')}; {loc}; scale={layer.get('scale')}; "
                    f"G={layer.get('compression_fill')}, "
                    f"E={layer.get('extension_fill')}")
        return str(ev)
    if kind == "plot":
        return (f"data={layer.get('data')}; style={layer.get('style', 'line')}; "
                f"fill={layer.get('fill')}; pen={layer.get('pen')}")
    if kind == "grdimage":
        return f"grid={layer.get('grid')}; cmap={layer.get('cmap')}"
    if kind == "histogram":
        return (f"data={layer.get('data')}; bin={layer.get('series')}; "
                f"type={layer.get('histtype', 0)} (counts); "
                f"fill={layer.get('fill')}; pen={layer.get('pen')}")
    if kind == "subplot":
        ids = ", ".join(str(p.get("id", "?"))
                        for p in layer.get("panels") or []
                        if isinstance(p, dict))
        return (f"{layer.get('nrows', '?')}x{layer.get('ncols', '?')}; "
                f"panels: {ids or '-'}; gap={layer.get('gap_cm', 'layout.panels')}")
    if kind in {"grdview", "plot3d"}:
        target = layer.get("grid") or layer.get("data")
        return (f"input={target}; cmap={layer.get('cmap')}; "
                f"perspective={layer.get('perspective', 'map.perspective')}; "
                f"zsize={layer.get('zsize', 'map.zsize')}")
    return "; ".join(f"{k}={v}" for k, v in layer.items()
                     if k not in {"id", "type"}) or "-"


def fmt(v, nd=2):
    if isinstance(v, float):
        return f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return str(v)


def render(plan):
    if not isinstance(plan, dict):
        raise SystemExit("plan.json: 顶层必须是 JSON 对象")

    def as_dict(key):
        value = plan.get(key)
        return value if isinstance(value, dict) else {}

    def as_list(key):
        value = plan.get(key)
        return value if isinstance(value, list) else []

    fig = as_dict("figure")
    m = as_dict("map")
    layout = as_dict("layout")
    els = [e for e in as_list("elements") if isinstance(e, dict)]
    out = []

    out.append(f"# 绘图计划：{plan.get('case', 'untitled')}\n")
    if plan.get("note"):
        out.append(f"> {plan['note']}\n")

    out.append("## 1. 画布与投影\n")
    out.append("| 项 | 值 |")
    out.append("|---|---|")
    rows = [
        ("渲染路径", plan.get("render_mode", "structured")),
        ("输出宽度 (cm)", fig.get("width_cm")),
        ("纸张 / 分辨率", f"{fig.get('media', 'auto')} / {fig.get('dpi', '-')} dpi"),
        ("页边距 (cm)", fig.get("page_margin_cm", 1.5)
         if fig.get("media", "auto") == "auto" else None),
        ("基础字号 (pt)", fig.get("base_font_pt")),
        ("标题字号 (pt)", fig.get("title_pt")),
        ("面板标签 (pt)", fig.get("panel_label_pt")),
        ("额外允许字号 (pt)", ", ".join(
            fmt(v, 1) for v in fig.get("font_sizes") or []
            if isinstance(v, (int, float))) or None),
        ("区域", m.get("region")),
        ("投影", m.get("projection")),
        ("图框尺寸 (cm)", " × ".join(
            fmt(v) for v in m.get("frame_cm") or []
            if isinstance(v, (int, float))) or "-"),
        ("图幅跨度 (km)", m.get("span_km")),
        ("斜轴/极射投影", "是" if m.get("oblique") else "否"),
    ]
    for k, v in rows:
        if v is not None:
            out.append(f"| {k} | {v} |")
    out.append("")

    layers = [x for x in as_list("layers") if isinstance(x, dict)]
    out.append("## 2. 数据图层\n")
    if not layers:
        out.append("（无数据图层）\n")
    else:
        out.append("| id | 类型 | 参数 |")
        out.append("|---|---|---|")
        for layer in layers:
            out.append(
                f"| {layer.get('id', '-')} "
                f"| {LAYER_LABEL.get(layer.get('type'), layer.get('type', '-'))} "
                f"| {layer_summary(layer)} |"
            )
        out.append("")

    out.append("## 3. 组件位置一览\n")
    if not els:
        out.append("（无组件）\n")
    else:
        out.append("| id | 类型 | 启用 | 锚点 | 偏移 (cm) | 尺寸 宽×高 (cm) | 占用格 |")
        out.append("|---|---|---|---|---|---|---|")
        for el in els:
            size = el.get("size_cm")
            if isinstance(size, (list, tuple)) and len(size) == 2:
                size_s = " × ".join(fmt(v) for v in size)
            elif size is None:
                size_s = "-"
            else:
                size_s = fmt(size)
            offset = el.get("offset_cm")
            offset_s = "/".join(fmt(v) for v in offset) if isinstance(offset, (list, tuple)) else "-"
            cells = el.get("cells") or []
            cells_s = " ".join(f"({c[0]},{c[1]})" for c in cells) if cells else "-"
            out.append(
                f"| {el.get('id', '-')} | {TYPE_LABEL.get(el.get('type'), el.get('type', '-'))} "
                f"| {'✅' if el.get('on', True) else '❌'} | {el.get('anchor', '-')} "
                f"| {offset_s} | {size_s} | {cells_s} |"
            )
        out.append("")

    grid = layout.get("grid")
    blank = layout.get("blank_cells") or []
    if grid:
        out.append("## 4. 空白区声明\n")
        out.append(f"网格 {grid[0]}×{grid[1]}，空白格：" +
                   ("、".join(f"({r},{c})" for r, c in blank) if blank else "未声明"))
        out.append("")

    panels = layout.get("panels")
    if isinstance(panels, dict):
        gap = panels.get("gap_cm", "-")
        gap_s = "/".join(fmt(v) for v in gap) if isinstance(gap, (list, tuple)) else fmt(gap)
        out.append("## 4.1 面板网格\n")
        out.append(f"{panels.get('rows', '?')} 行 × {panels.get('cols', '?')} 列，"
                   f"间隙 {gap_s} cm。measure.py 会按此核对面板数量、尺寸与间距。")
        out.append("")

    out.append("## 校验\n")
    out.append("```bash\npython3 scripts/preflight.py plan.json"
               "          # 同时写 plan 同目录的 preflight.json\n```")
    out.append("\n退出码 0 才进入绘图阶段。规则 R1–R23 见 preflight.py docstring。")
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--output", default="plan.md")
    args = ap.parse_args()
    text = render(json.loads(Path(args.plan).read_text()))
    Path(args.output).write_text(text)
    print(f"wrote {args.output} ({len(text)} bytes)")


if __name__ == "__main__":
    main()