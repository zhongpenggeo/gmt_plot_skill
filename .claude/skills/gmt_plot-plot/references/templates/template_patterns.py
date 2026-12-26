#!/usr/bin/env python3
"""图案/纹理填充模板：多边形 + GMT pattern（含栅格图案）+ 图案图例。

适用：岩性/土地利用/分区填色，需要网纹、点纹、栅格纹理而不是纯色。

GMT 填充串：
    p8p         内置图案 8（p1p..p90p 为内置编号）
    p24+r300    栅格图案 24，300 dpi（低 dpi 在大图里会糊）
    @file.png   自定义图案文件；+r 同样可加

数据：每个 LAYERS 项的 data 指向 GMT 多段多边形文件（> 开头）。不同类别
若在同一个文件里，按文件顺序拆成多个 LAYERS 项分别给图案。

使用：复制到 build/plot.py，改 CONFIG，运行，再跑 measure。
本脚本不读 plan.json；CONFIG 必须与 plan 对齐（finalize --rerun 会删 plan 后重跑）。
"""
import io
import json
import os
import pathlib

import pygmt

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE
# 数据路径相对工作区根目录；这也避免 GMT 长绝对输入路径崩溃。
if OUT.name == "build":
    ROOT = OUT.parent
elif OUT.name == "proto" and OUT.parent.name == "build":
    ROOT = OUT.parent.parent
else:
    ROOT = OUT
os.chdir(ROOT)
STEPS = OUT / "steps"
STEPS.mkdir(parents=True, exist_ok=True)
for _stale in STEPS.glob("*.pdf"):
    _stale.unlink()
PLAN = ROOT / "plan.json"                   # 只写入 manifest，不在运行时读取

# ============================== CONFIG ==================================
# 这些值与 plan.json 必须一致：脚本本身不读 plan。
REGION = [0, 10, 0, 10]     # 地图范围 = plan.map.region
PROJECTION = "X9c/7c"       # 地图投影（cm）= plan.map.projection
PAGE_W, PAGE_H = 13.0, 10.0 # 页面尺寸（cm）= plan.figure.page_cm
MARGIN = 1.5                # 页边距（cm）= plan.figure.page_margin_cm
FRAME = ["af", "WSne"]
MAP_FILL = "white"          # 底图填充；None = 不填
COAST = None                # 可选海岸线参数，如 {"shorelines": "0.4p,gray30"}
LEGEND = True
LEGEND_POS = "JTR+jTR+o0.2c"   # 图例位置：右上角，向外 0.2cm
LEGEND_BOX = "+gwhite+p0.5p,gray40"
SWATCH_CM = 0.55            # 图例色块边长（cm）
SWATCH_PEN = "0.5p,black"
TITLE = ""
TITLE_PT = 10

# 每一层 = 一个多边形文件 + 一种图案。按绘制顺序排列（后画的在上）。
LAYERS = [
    {"data": "units_a.txt", "fill": "p8p",         "pen": "0.4p,black",
     "label": "Unit A"},
    {"data": "units_b.txt", "fill": "p24+r300",    "pen": "0.4p,black",
     "label": "Unit B"},
    {"data": "units_c.txt", "fill": "gray80",      "pen": "0.4p,black",
     "label": "Unit C (solid)"},
]
# ========================================================================

pygmt.config(
    PS_MEDIA=f"{PAGE_W:g}cx{PAGE_H:g}c",
    MAP_FRAME_TYPE="plain",
    FONT_ANNOT_PRIMARY="8p,Helvetica,black",
    FONT_LABEL="8p,Helvetica,black",
)

fig = pygmt.Figure()
# GMT/PyGMT starts the first plot one inch inside the page. Reset to the true
# lower-left corner so page coordinates and MARGIN are absolute.
fig.shift_origin(xshift="0c", yshift="0c")

manifest = []


def snap(idx, sid, kind):
    name = f"{idx:02d}_{sid}.pdf"
    fig.savefig(STEPS / name, crop=False)
    manifest.append({"index": idx, "id": sid, "kind": kind, "file": name})


# ---------------------------------------------------------------- title
# 页面级标题必须在任何面板/地图投影之前画，或者给 text 显式页面投影。
# 否则它会继承最后一次 basemap 的 X9c/7c，坐标被解释成地图坐标而跑到框外。
if TITLE:
    fig.text(x=PAGE_W / 2, y=PAGE_H - MARGIN / 2, text=TITLE,
             region=[0, PAGE_W, 0, PAGE_H],
             projection=f"X{PAGE_W:g}c/{PAGE_H:g}c",
             font=f"{TITLE_PT}p,Helvetica-Bold,black",
             justify="CT", no_clip=True)

# ---------------------------------------------------------------- map
fig.shift_origin(xshift=f"{MARGIN:g}c", yshift=f"{MARGIN:g}c")
base = dict(region=REGION, projection=PROJECTION)
fig.basemap(frame=FRAME, **base)
if MAP_FILL:
    fig.coast(**base, land=MAP_FILL, water="white")
if COAST:
    fig.coast(**base, **COAST)

for layer in LAYERS:
    fig.plot(data=layer["data"], fill=layer["fill"],
             pen=layer.get("pen", "0.4p,black"), **base)
snap(1, "frame", "frame")

# ---------------------------------------------------------------- legend
# GMT 图例用文本规范（S 行），PyGMT 0.19 的 spec 不接受 dict 列表。
if LEGEND:
    lines = []
    for layer in LAYERS:
        label = layer.get("label", layer["data"])
        lines.append(f"S 0.15c r {SWATCH_CM:g}c {layer['fill']} {SWATCH_PEN} "
                     f"0.2c {label}")
    fig.legend(spec=io.StringIO("\n".join(lines) + "\n"), position=LEGEND_POS,
               box=LEGEND_BOX)
    snap(len(manifest) + 1, "legend", "element")

# ---------------------------------------------------------------- output
fig.savefig(OUT / "out.pdf", crop=False)
(OUT / "manifest.json").write_text(json.dumps({
    "plan": str(PLAN.resolve()),
    "final": str(OUT / "out.pdf"),
    "page_cm": [PAGE_W, PAGE_H],
    "steps_mode": "compact",
    "steps": manifest,
}, ensure_ascii=False, indent=2))
print("rendered", len(manifest), "steps ->", OUT / "out.pdf")
