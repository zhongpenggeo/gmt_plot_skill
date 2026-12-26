#!/usr/bin/env python3
"""XY 多面板模板：折线/散点/误差棒/置信带 + 共享轴标题 + 图例。

适用：多子图曲线对比、剖面/时间序列 2x2、对数轴、带误差棒或填色带的
定量图。面板几何由 CONFIG 决定，必须与 plan.json 一致：

    "layout": {"panels": {"rows": 2, "cols": 2, "gap_cm": [0.5, 0.6]}}
    "map":    {"frame_cm": [5.0, 4.0]}

measure.py 会核对面板数量、每个面板尺寸与行列间距。本脚本不读 plan.json；
finalize --rerun 会删掉 plan 后重跑。

用法：复制到 build/plot.py，改 CONFIG 与 SERIES，运行，再跑 measure。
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
ROWS, COLS = 2, 2
GAP_CM = [0.5, 0.6]                   # 列间距、行间距（cm）
SUB_W, SUB_H = 5.0, 3.6               # 单面板图框（cm）= plan.map.frame_cm
PAGE_W, PAGE_H = 14.0, 12.0           # 页面（cm）= plan.figure.page_cm
MARGIN = 1.5                          # 页边距（cm）
BASE_PT = 8                           # 轴注记字号（pt）
TITLE = ""                            # 整图标题
TITLE_PT = 10
XLABEL = "Distance (km)"              # 共享 x 轴标题；空 = 不画
YLABEL = "Amplitude"                  # 共享 y 轴标题；空 = 不画
LABEL_PT = 9
LOG_X = False                         # 每个面板可单独覆盖
LOG_Y = False
BG_FILL = None                        # 例如 "gray95"；None = 不填
BG_PEN = "none"
GRID = True                           # 画 GMT 网格线；plan 不用它做验收

# 面板按行优先排列。region 必填；tag 画在左上角；xlabel/ylabel 可覆盖全局。
# 如果某面板只是同一数据的不同缩放，也可以只改 region。
PANELS = [
    {"region": [0, 10, 0, 5], "tag": "(a)", "xlabel": "Distance (km)"},
    {"region": [0, 10, 0, 5], "tag": "(b)", "xlabel": "Distance (km)"},
    {"region": [0.1, 10, 1, 20], "tag": "(c)", "xlabel": "Distance (km)",
     "ylabel": "Count", "log_y": True},
    {"region": [0.1, 10, 1, 20], "tag": "(d)", "xlabel": "Distance (km)",
     "ylabel": "Count", "log_y": True},
]

# 每一组数据 = 一个面板里的一层。键：
#   panel     1-based 面板编号（行优先）
#   kind      line | points | errorbar | band
#   data      文件路径（GMT 表）；与 x/y 二选一
#   x, y      列表；band 用 y1/y2
#   style     points 的符号，如 "c0.18c"；errorbar 默认 "c0.15c"
#   fill/pen  颜色与线宽
#   label     图例文字；空 = 不进图例
SERIES = [
    {"panel": 1, "kind": "line", "x": [1, 2, 3, 4, 5], "y": [1, 2, 1.5, 3, 2.5],
     "pen": "0.9p,steelblue", "label": "Observed"},
    {"panel": 1, "kind": "points", "x": [1, 2, 3, 4, 5], "y": [1, 2, 1.5, 3, 2.5],
     "style": "c0.18c", "fill": "steelblue", "pen": "0.4p,black"},
    {"panel": 2, "kind": "band", "x": [1, 2, 3, 4, 5],
     "y1": [0.5, 1.2, 0.9, 2.1, 1.7], "y2": [1.5, 2.8, 2.1, 3.9, 3.3],
     "fill": "gray80", "pen": "none", "label": "95% CI"},
    {"panel": 3, "kind": "errorbar", "x": [1, 2, 3, 4],
     "y": [5, 9, 14, 18], "yerr": [1, 2, 3, 2],
     "pen": "0.9p,red", "fill": "red", "label": "Count"},
]

# 图例：页面绝对坐标（cm，原点左下）；用 anchor 指定 x,y 对应哪个角。
LEGEND = True
LEGEND_X = PAGE_W - MARGIN - 0.8
LEGEND_Y = None                # None = 紧贴面板网格上沿之上
LEGEND_ANCHOR = "TR"
LEGEND_BOX = "+gwhite+p0.5p,gray40"
# ========================================================================

gx, gy = (GAP_CM if isinstance(GAP_CM, (list, tuple)) else (GAP_CM, GAP_CM))
gx, gy = float(gx), float(gy)
if LEGEND_Y is None:
    LEGEND_Y = MARGIN + ROWS * SUB_H + (ROWS - 1) * gy + 0.85
if len(PANELS) != ROWS * COLS:
    sys.exit(f"PANELS 有 {len(PANELS)} 个，但 {ROWS}x{COLS}={ROWS * COLS}；"
             "面板数与 plan.layout.panels 必须一致")

need_w = COLS * SUB_W + (COLS - 1) * gx + 2 * MARGIN
need_h = ROWS * SUB_H + (ROWS - 1) * gy + 2 * MARGIN
if need_w > PAGE_W + 0.05 or need_h > PAGE_H + 0.05:
    print(f"WARNING: panels need {need_w:.1f}x{need_h:.1f}cm but page is "
          f"{PAGE_W:g}x{PAGE_H:g}cm", file=sys.stderr)

pygmt.config(
    PS_MEDIA=f"{PAGE_W:g}cx{PAGE_H:g}c",
    MAP_FRAME_TYPE="plain",
    FONT_ANNOT_PRIMARY=f"{BASE_PT}p,Helvetica,black",
    FONT_LABEL=f"{LABEL_PT}p,Helvetica,black",
    FONT_TITLE=f"{LABEL_PT}p,Helvetica,black",
    FONT_HEADING=f"{LABEL_PT + 1}p,Helvetica-Bold,black",
)

fig = pygmt.Figure()
# GMT/PyGMT puts the first plot one inch inside the page; reset before using
# absolute page coordinates (title, shared labels, legend).
fig.shift_origin(xshift="0c", yshift="0c")

manifest = []


def snap(idx, sid, kind):
    name = f"{idx:02d}_{sid}.pdf"
    fig.savefig(STEPS / name, crop=False)
    manifest.append({"index": idx, "id": sid, "kind": kind, "file": name})


def page_text(x, y, text, **kw):
    """Text in absolute page cm, independent of the current panel projection."""
    kw.setdefault("no_clip", True)
    fig.text(x=x, y=y, text=text, region=[0, PAGE_W, 0, PAGE_H],
             projection=f"X{PAGE_W:g}c/{PAGE_H:g}c", **kw)


def projection(log_x, log_y):
    """X<w>c/<h>c with optional l (log) per axis, e.g. X5c/3.6cl."""
    return (f"X{SUB_W:g}c{('l' if log_x else '')}/"
            f"{SUB_H:g}c{('l' if log_y else '')}")


def plot_series(s, base):
    """Draw one series dict; add new kinds here, do not hand-place coordinates."""
    kind = s.get("kind", "line")
    if kind == "errorbar" and "data" not in s:
        # GMT's -E y wants three columns: x, y, y-error.
        data = list(zip(s["x"], s["y"], s.get("yerr", [0] * len(s["x"]))))
        fig.plot(**base, data=data, style=s.get("style", "c0.15c"),
                 fill=s.get("fill", "black"), pen=s.get("pen", "0.8p,black"),
                 error_bar=s.get("error_bar", "y"))
        return
    kw = {k: s[k] for k in ("data", "x", "y") if k in s}
    if kind == "line":
        fig.plot(**base, pen=s.get("pen", "0.8p,black"), **kw)
    elif kind == "points":
        fig.plot(**base, style=s.get("style", "c0.18c"),
                 fill=s.get("fill", "black"), pen=s.get("pen", "0.3p,black"),
                 **kw)
    elif kind == "errorbar":
        fig.plot(**base, style=s.get("style", "c0.15c"),
                 fill=s.get("fill", "black"), pen=s.get("pen", "0.8p,black"),
                 error_bar=s.get("error_bar", "y"), **kw)
    elif kind == "band":
        xs = list(s["x"]) + list(reversed(s["x"]))
        ys = list(s["y1"]) + list(reversed(s["y2"]))
        pen = s.get("pen", "none")
        fig.plot(**base, x=xs, y=ys, fill=s.get("fill", "gray80"),
                 pen=False if pen in (None, "none") else pen, close=True)
    else:
        raise ValueError(f"unknown SERIES kind: {kind}")


def legend_spec():
    lines = []
    for s in SERIES:
        if not s.get("label"):
            continue
        kind = s.get("kind", "line")
        if kind == "line":
            lines.append(f"S 0.25c - 0.5c - {s.get('pen', '0.8p,black')} "
                         f"0.5c {s['label']}")
        elif kind == "band":
            lines.append(f"S 0.2c r 0.35c/0.2c {s.get('fill', 'gray80')} "
                         f"0.3p,black 0.5c {s['label']}")
        else:
            lines.append(f"S 0.2c c 0.16c {s.get('fill', 'black')} "
                         f"0.3p,black 0.5c {s['label']}")
    return "\n".join(lines) + "\n" if lines else ""


# ---------------------------------------------------------------- page furniture
# Draw title and shared axis labels before panels, in page coordinates.
if TITLE:
    page_text(PAGE_W / 2, PAGE_H - 0.55, TITLE,
              font=f"{TITLE_PT}p,Helvetica-Bold,black", justify="CT")
if XLABEL:
    page_text(PAGE_W / 2, MARGIN / 2, XLABEL,
              font=f"{LABEL_PT}p,Helvetica,black", justify="CT")
if YLABEL:
    page_text(MARGIN / 2, MARGIN + (ROWS * SUB_H + (ROWS - 1) * gy) / 2, YLABEL,
              font=f"{LABEL_PT}p,Helvetica,black", justify="CB", angle=90)

# ---------------------------------------------------------------- panels
# Bottom row first; relative shifts only. W/S capitals only on outer edges.
order = [(r, c) for r in range(ROWS - 1, -1, -1) for c in range(COLS)]
fig.shift_origin(xshift=f"{MARGIN:g}c", yshift=f"{MARGIN:g}c")
cur_x = cur_y = MARGIN          # track the current plot origin, in page cm

for n, (r, c) in enumerate(order):
    if n:
        pr, pc = order[n - 1]
        dx = (c - pc) * (SUB_W + gx)
        dy = (pr - r) * (SUB_H + gy)
        fig.shift_origin(xshift=f"{dx:g}c", yshift=f"{dy:g}c")
        cur_x += dx
        cur_y += dy

    idx = r * COLS + c
    spec = PANELS[idx]
    lx, ly = spec.get("log_x", LOG_X), spec.get("log_y", LOG_Y)
    base = dict(region=spec["region"], projection=projection(lx, ly))

    if BG_FILL:
        x0, x1, y0, y1 = spec["region"][:4]
        fig.plot(**base, x=[x0, x1, x1, x0], y=[y0, y0, y1, y1],
                 fill=BG_FILL, pen=BG_PEN, close=True)

    for s in SERIES:
        if s.get("panel") == idx + 1:
            plot_series(s, base)

    axes = ("W" if c == 0 else "w") + ("S" if r == ROWS - 1 else "s") + "ne"
    # A global shared label wins; per-panel labels only when the global one is
    # empty. This avoids the same label being drawn twice.
    xlab = "" if XLABEL else spec.get("xlabel", "")
    ylab = "" if YLABEL else spec.get("ylabel", "")
    if xlab:
        axes += f"+l{xlab}"
    if ylab:
        axes += f"+l{ylab}"
    frame = ["af" + ("g" if GRID else "")]
    if spec.get("tag"):
        frame = ["af" + ("g" if GRID else ""),
                 axes + f"+t{spec['tag']}"]
    else:
        frame = ["af" + ("g" if GRID else ""), axes]
    fig.basemap(**base, frame=frame)

snap(len(manifest) + 1, "layout", "frame")

# ---------------------------------------------------------------- legend
if LEGEND and legend_spec():
    # Move the origin back to the page corner: shift_origin is relative, and
    # Position(..., cstype="plotcoords") is measured from that lower-left origin.
    fig.shift_origin(xshift=f"{-cur_x:g}c", yshift=f"{-cur_y:g}c")
    fig.legend(spec=io.StringIO(legend_spec()),
               position=Position((LEGEND_X, LEGEND_Y),
                                 cstype="plotcoords", anchor=LEGEND_ANCHOR),
               box=LEGEND_BOX)
    snap(len(manifest) + 1, "legend", "element")

fig.savefig(OUT / "out.pdf", crop=False)
(OUT / "manifest.json").write_text(json.dumps({
    "plan": str(PLAN.resolve()),
    "final": str(OUT / "out.pdf"),
    "page_cm": [PAGE_W, PAGE_H],
    "steps_mode": "compact",
    "steps": manifest,
}, ensure_ascii=False, indent=2))
print("rendered", len(manifest), "steps ->", OUT / "out.pdf")
