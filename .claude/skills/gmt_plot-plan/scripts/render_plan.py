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


def fmt(v, nd=2):
    if isinstance(v, float):
        return f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return str(v)


def render(plan):
    fig = plan.get("figure", {})
    m = plan.get("map", {})
    layout = plan.get("layout", {})
    els = plan.get("elements", [])
    out = []

    out.append(f"# 绘图计划：{plan.get('case', 'untitled')}\n")
    if plan.get("note"):
        out.append(f"> {plan['note']}\n")

    out.append("## 1. 画布与投影\n")
    out.append("| 项 | 值 |")
    out.append("|---|---|")
    rows = [
        ("输出宽度 (cm)", fig.get("width_cm")),
        ("纸张 / 分辨率", f"{fig.get('media', '-')} / {fig.get('dpi', '-')} dpi"),
        ("基础字号 (pt)", fig.get("base_font_pt")),
        ("标题字号 (pt)", fig.get("title_pt")),
        ("面板标签 (pt)", fig.get("panel_label_pt")),
        ("区域", m.get("region")),
        ("投影", m.get("projection")),
        ("图框尺寸 (cm)", " × ".join(fmt(v) for v in m.get("frame_cm", [])) or "-"),
        ("图幅跨度 (km)", m.get("span_km")),
        ("斜轴/极射投影", "是" if m.get("oblique") else "否"),
    ]
    for k, v in rows:
        if v is not None:
            out.append(f"| {k} | {v} |")
    out.append("")

    out.append("## 2. 组件位置一览\n")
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
        out.append("## 3. 空白区声明\n")
        out.append(f"网格 {grid[0]}×{grid[1]}，空白格：" +
                   ("、".join(f"({r},{c})" for r, c in blank) if blank else "未声明"))
        out.append("")

    out.append("## 4. 校验\n")
    out.append("```bash\npython3 scripts/preflight.py plan.json\n```")
    out.append("\n退出码 0 才进入绘图阶段。规则 R1–R14 见 preflight.py docstring。")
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