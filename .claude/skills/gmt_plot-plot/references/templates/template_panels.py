#!/usr/bin/env python3
"""多面板/组合图模板：按绝对网格逐面板绘制 + 每面板一张快照。

适用：同行多子图、2x2 对比、剖面+平面组合等结构化渲染器未覆盖的版式。
面板几何由 CONFIG 决定，并必须与 plan.json 的 layout.panels 一致：

    "layout": {"panels": {"rows": 2, "cols": 2, "gap_cm": 0.3}}
    "map":    {"frame_cm": [5.0, 4.0]}        # 单个面板的图框尺寸

measure.py 会按 layout.panels 核对面板数量、每个面板尺寸和行列间距。

这里不用 fig.subplot：GMT 的 subplot 会在 margins 之外自动加刻度/注记空间，
实际面板间距不可控，会和 plan 的 gap_cm 对不上。改为按
``x = MARGIN + col*(SUB_W+GAP)``、``y = MARGIN + row*(SUB_H+GAP)`` 计算位置，
逐面板 shift_origin，间距就是 CONFIG 里的值。

使用：复制到 build/gmt_plot_hand.py，改 CONFIG，运行，再跑 measure。
"""
import json
import pathlib
import sys

import pygmt

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE
STEPS = OUT / "steps"
STEPS.mkdir(parents=True, exist_ok=True)
PLAN = OUT.parent / "plan.json"

if not PLAN.exists():
    sys.exit(f"{PLAN} 不存在：先写最小 plan.json（render_mode='template'）")
plan = json.loads(PLAN.read_text())
if plan.get("render_mode") not in (None, "template", "handwritten"):
    sys.exit(f"{PLAN}: render_mode={plan.get('render_mode')!r}，模板路线应为 'template'")

fig_plan = plan.get("figure") if isinstance(plan.get("figure"), dict) else {}
layout = plan.get("layout") if isinstance(plan.get("layout"), dict) else {}
plan_panels = layout.get("panels") if isinstance(layout.get("panels"), dict) else {}

# ============================== CONFIG ==================================
# 面板按行优先排列：PANELS[0] 在左上，PANELS[1] 在右上，依此类推。
# 数量必须等于 rows*cols；每个 dict 的键都可省略。
PANELS = [
    {"grid": "panel_a.nc", "cmap": "geo", "region": [0, 1, 0, 1],
     "coast": {"shorelines": "0.4p,gray30"},
     "title": "(a) Study area"},
    {"grid": "panel_b.nc", "cmap": "turbo", "region": [0, 1, 0, 1],
     "coast": {"shorelines": "0.4p,gray30"},
     "title": "(b) Anomaly"},
]
ROWS = plan_panels.get("rows", 1)     # 行数，与 plan.layout.panels.rows 一致
COLS = plan_panels.get("cols", len(PANELS))   # 列数
GAP_CM = plan_panels.get("gap_cm", 0.3)       # 图框之间的净间距（cm），数字或 [dx,dy]
SUB_W, SUB_H = 5.0, 4.0               # 单个面板图框（cm），= plan.map.frame_cm
MAP_FILL = None                       # 如 "white"；None = 不填底
TITLE_PT = 9                          # 面板标题字号（pt）
MAIN_TITLE = ""                       # 整图标题；空 = 不画
MAIN_TITLE_PT = 10
# ========================================================================

PAGE_W, PAGE_H = 15.0, 11.0         # 2x2@5x3.5cm + 0.6cm 间距 + 页边距也够
if fig_plan.get("page_cm"):
    PAGE_W, PAGE_H = (float(v) for v in fig_plan["page_cm"])
MARGIN = float(fig_plan.get("page_margin_cm", 1.5))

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
)

fig = pygmt.Figure()
manifest = []


def snap(idx, sid, kind):
    name = f"{idx:02d}_{sid}.pdf"
    fig.savefig(STEPS / name, crop=False)
    manifest.append({"index": idx, "id": sid, "kind": kind, "file": name})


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

    if spec.get("grid"):
        fig.grdimage(grid=spec["grid"], cmap=spec.get("cmap", "geo"), **common)
    if MAP_FILL:
        fig.coast(**common, land=MAP_FILL, water="white")
    if spec.get("coast"):
        fig.coast(**common, **spec["coast"])

    # W/S 大写 = 该边画注记；小写 w/s/n/e = 只画刻度和边框。
    axes = ("W" if c == 0 else "w") + ("S" if r == ROWS - 1 else "s") + "ne"
    if spec.get("title"):
        axes += f"+t{spec['title']}"
    fig.basemap(frame=["af", axes], **common)

    snap(n + 1, f"panel_{r * COLS + c + 1}", "panel")

# 整图标题（可选）
if MAIN_TITLE:
    fig.text(x=PAGE_W / 2, y=PAGE_H - 0.5, text=MAIN_TITLE,
             font=f"{MAIN_TITLE_PT}p,Helvetica-Bold,black",
             justify="CT", no_clip=True)
    snap(len(order) + 1, "title", "text")

fig.savefig(OUT / "out.pdf", crop=False)
(OUT / "manifest.json").write_text(json.dumps({
    "plan": str(PLAN.resolve()),
    "final": str(OUT / "out.pdf"),
    "page_cm": [PAGE_W, PAGE_H],
    "steps": manifest,
}, ensure_ascii=False, indent=2))
print("rendered", len(manifest), "steps ->", OUT / "out.pdf")