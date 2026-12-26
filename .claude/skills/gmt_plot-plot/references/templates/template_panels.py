#!/usr/bin/env python3
"""多面板/组合图模板：按绝对网格逐面板绘制 + 一个紧凑 layout 检查点。

适用：同行多子图、2x2 对比、剖面+平面组合、每格内容不同的网格变体等
结构化渲染器未覆盖的版式。面板几何由 CONFIG 决定，并必须与 plan.json 的
layout.panels 一致：

    "layout": {"panels": {"rows": 2, "cols": 2, "gap_cm": [0.4, 0.8]}}
    "map":    {"frame_cm": [5.0, 4.0]}        # 单个面板的图框尺寸

measure.py 会按 layout.panels 核对面板数量、每个面板尺寸和行列间距。
本脚本不读 plan.json；CONFIG 里的 ROWS/COLS/GAP_CM/SUB_W/SUB_H/PAGE 必须与
plan 对齐，否则 measure 会如实报差异。finalize --rerun 会删掉 plan 后重跑本脚本。

这里不用 fig.subplot：GMT 的 subplot 会在 margins 之外自动加刻度/注记空间，
实际面板间距不可控，会和 plan 的 gap_cm 对不上。改为按
``x = MARGIN + col*(SUB_W+GAP)``、``y = MARGIN + row*(SUB_H+GAP)`` 计算位置，
逐面板 shift_origin，间距就是 CONFIG 里的值。

使用：复制到 build/plot.py，改 CONFIG，运行，再跑 measure。
"""
import io
import json
import os
import pathlib
import sys

import pygmt
from pygmt.params import Position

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
# 面板按行优先排列：PANELS[0] 在左上，PANELS[1] 在右上，依此类推。
# 数量必须等于 rows*cols；每个 dict 的键都可省略。
#
# 每个 panel 可用键：
#   grid/cmap/region/coast    默认 draw_panel_content() 会消费的底图字段
#   title                     画在该面板 frame 上的标题（GMT +t）
#   label                     面板右上角的白底黑框标签（如 "Original"）
#   label_pt / label_bold     可选，覆盖全局 PANEL_LABEL_PT / PANEL_LABEL_BOLD
PANELS = [
    {"grid": "panel_a.nc", "cmap": "geo", "region": [0, 1, 0, 1],
     "coast": {"shorelines": "0.4p,gray30"},
     "title": "(a) Study area", "label": "Original"},
    {"grid": "panel_b.nc", "cmap": "turbo", "region": [0, 1, 0, 1],
     "coast": {"shorelines": "0.4p,gray30"},
     "title": "(b) Anomaly", "label": "Equalized"},
]
ROWS = 1                              # 行数 = plan.layout.panels.rows
COLS = len(PANELS)                    # 列数 = plan.layout.panels.cols
GAP_CM = 0.3                          # 面板净间距（cm），数字或 [dx,dy]
SUB_W, SUB_H = 5.0, 4.0               # 单个面板图框（cm）= plan.map.frame_cm
PAGE_W, PAGE_H = 15.0, 11.0           # 页面尺寸（cm）= plan.figure.page_cm
MARGIN = 1.5                          # 页边距（cm）= plan.figure.page_margin_cm
MAP_FILL = None                       # 如 "white"；None = 不填底
TITLE_PT = 9                          # 面板标题字号（pt）
MAIN_TITLE = ""                       # 整图标题；空 = 不画
MAIN_TITLE_PT = 10
PANEL_LABEL_PT = 10.4                 # 面板标签字号（pt）
PANEL_LABEL_BOLD = True

# 跨面板共享色标：页面绝对坐标（cm，原点左下），在面板之前画。
# 每一项：
#   cmap/label/frame/nan/H   同 pygmt.Figure.colorbar
#   x, y                     色标左上/左下锚点的页面 cm 坐标
#   length, width             cm；horizontal=True 时 length 是长边
#   anchor                   默认 "BL"；用 "BC" 可让 x 表示中心
SHARED_COLORBARS = [
    # {"cmap": "geo", "label": "Elevation (m)", "x": PAGE_W / 2, "y": 1.0,
    #  "length": 12.0, "width": 0.4, "horizontal": True, "anchor": "BC",
    #  "frame": ["a500", "+lElevation (m)"], "nan": True},
]
# ========================================================================

if len(PANELS) != ROWS * COLS:
    sys.exit(f"PANELS 有 {len(PANELS)} 个，但 {ROWS}x{COLS}={ROWS * COLS}；"
             "面板数与 plan.layout.panels 必须一致")

gx, gy = ((float(GAP_CM), float(GAP_CM))
          if isinstance(GAP_CM, (int, float)) else (float(GAP_CM[0]), float(GAP_CM[1])))

need_w = COLS * SUB_W + (COLS - 1) * gx + 2 * MARGIN
need_h = ROWS * SUB_H + (ROWS - 1) * gy + 2 * MARGIN
if need_w > PAGE_W + 0.05 or need_h > PAGE_H + 0.05:
    print(f"WARNING: panels need {need_w:.1f}x{need_h:.1f}cm but page is "
          f"{PAGE_W:g}x{PAGE_H:g}cm; enlarge figure.page_cm or reduce "
          f"SUB_W/SUB_H/GAP_CM", file=sys.stderr)

pygmt.config(
    PS_MEDIA=f"{PAGE_W:g}cx{PAGE_H:g}c",
    MAP_FRAME_TYPE="plain",
    FONT_ANNOT_PRIMARY="8p,Helvetica,black",
    FONT_LABEL="8p,Helvetica,black",
    FONT_TITLE=f"{TITLE_PT}p,Helvetica,black",
    FONT_HEADING=f"{PANEL_LABEL_PT}p,Helvetica-Bold,black",
)

fig = pygmt.Figure()
# GMT/PyGMT starts the first plot one inch inside the page. Reset to the true
# lower-left corner so MARGIN, panel gaps and page coordinates are absolute.
# Without this, every panel is shifted ~2.54 cm right/up and can leave the page.
fig.shift_origin(xshift="0c", yshift="0c")
manifest = []


def snap(idx, sid, kind):
    name = f"{idx:02d}_{sid}.pdf"
    fig.savefig(STEPS / name, crop=False)
    manifest.append({"index": idx, "id": sid, "kind": kind, "file": name})


def draw_panel_content(n, spec, common):
    """Draw one panel's map content.

    默认只处理 grid/coast/MAP_FILL。每格内容不同（掩膜、直方图均衡、裁剪图像
    等）时，直接在这个函数里按 ``spec["kind"]``/``n`` 分支，或替换函数体。
    不要在调用方重新手算面板坐标。
    """
    if spec.get("grid"):
        fig.grdimage(grid=spec["grid"], cmap=spec.get("cmap", "geo"), **common)
    if MAP_FILL:
        fig.coast(**common, land=MAP_FILL, water="white")
    if spec.get("coast"):
        fig.coast(**common, **spec["coast"])


# ---------------------------------------------------------------- page furniture
# 先画页面级内容：整图标题、跨面板共享色标。此时原点在页面左下，使用
# plotcoords/显式 X 页面投影，不要依赖最后一个面板的投影。
if MAIN_TITLE:
    fig.text(x=PAGE_W / 2, y=PAGE_H - 0.5, text=MAIN_TITLE,
             region=[0, PAGE_W, 0, PAGE_H],
             projection=f"X{PAGE_W:g}c/{PAGE_H:g}c",
             font=f"{MAIN_TITLE_PT}p,Helvetica-Bold,black",
             justify="CT", no_clip=True)

for cb in SHARED_COLORBARS:
    pos = Position((cb["x"], cb["y"]), cstype="plotcoords",
                   anchor=cb.get("anchor", "BL"))
    fig.colorbar(
        cmap=cb["cmap"],
        position=pos,
        length=f"{float(cb['length']):g}c",
        width=f"{float(cb['width']):g}c",
        orientation="horizontal" if cb.get("horizontal") else "vertical",
        frame=cb.get("frame", []),
        nan=cb.get("nan", False),
        H=cb.get("H", True),          # 关掉 GMT 6.5+ 的色标字号自动缩放
    )
    snap(len(manifest) + 1, f"colorbar_{len(manifest) + 1}", "colorbar")

# ---------------------------------------------------------------- panels
# 从底行往上画：每次只做相对位移，免得到处维护绝对坐标。
# 内圈面板只留刻度、不留注记（小写 w/s），间距不会被刻度文字撑大。
order = [(r, c) for r in range(ROWS - 1, -1, -1) for c in range(COLS)]
fig.shift_origin(xshift=f"{MARGIN:g}c", yshift=f"{MARGIN:g}c")

for n, (r, c) in enumerate(order):
    if n:
        pr, pc = order[n - 1]
        fig.shift_origin(
            xshift=f"{(c - pc) * (SUB_W + gx):g}c",
            yshift=f"{(pr - r) * (SUB_H + gy):g}c")

    spec = PANELS[r * COLS + c]
    common = dict(region=spec["region"],
                  projection=f"X{SUB_W:g}c/{SUB_H:g}c")

    draw_panel_content(n, spec, common)

    # W/S 大写 = 该边画注记；小写 w/s/n/e = 只画刻度和边框。
    axes = ("W" if c == 0 else "w") + ("S" if r == ROWS - 1 else "s") + "ne"
    if spec.get("title"):
        axes += f"+t{spec['title']}"
    fig.basemap(frame=["af", axes], **common)

    if spec.get("label"):
        pt = float(spec.get("label_pt", PANEL_LABEL_PT))
        weight = "Bold" if spec.get("label_bold", PANEL_LABEL_BOLD) else ""
        fig.text(position="TR", offset=("-0.25c", "-0.25c"),
                 text=spec["label"], justify="TR",
                 font=f"{pt:g}p,Helvetica{'-' + weight if weight else ''},black",
                 fill="white", pen="0.6p,black",
                 clearance="0.14c/0.07c", no_clip=True)

snap(len(manifest) + 1, "layout", "frame")

fig.savefig(OUT / "out.pdf", crop=False)
(OUT / "manifest.json").write_text(json.dumps({
    "plan": str(PLAN.resolve()),
    "final": str(OUT / "out.pdf"),
    "page_cm": [PAGE_W, PAGE_H],
    "steps_mode": "compact",
    "steps": manifest,
}, ensure_ascii=False, indent=2))
print("rendered", len(manifest), "steps ->", OUT / "out.pdf")
