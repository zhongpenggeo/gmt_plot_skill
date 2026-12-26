#!/usr/bin/env python3
"""3D 柱状/杆状模板：plot3d 竖柱 + 按 z 着色 + 色标。

适用：站点/网格上的三维柱、事件数量、分层幅度等。数据每行 4 列：

    x  y  z  width
    -  -  -  -----
    |  |  |  柱直径（cm），也可用 CONFIG.STYLE 里的固定值
    |  |  柱顶高度（数据单位）
    |  水平坐标
    水平坐标

使用与契约同 template_3d_surface.py：复制、改 CONFIG、保留 plan/steps/manifest。
本脚本不读 plan.json；CONFIG 必须与 plan 对齐（finalize --rerun 会删 plan 后重跑）。
"""
import json
import os
import pathlib
import sys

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
DATA = "bars.txt"           # 4 列：x y z width（见 docstring）
REGION = [0, 10, 0, 10, 0, 10]   # [xmin,xmax,ymin,ymax,zmin,zmax]；zmin 通常是 0
PROJECTION = "X8c/6c"       # 平面脚印（cm）；透视 + 色标后整体约 11cm 宽
ZSIZE = "3.5c"              # 垂直轴长度（cm）
PERSPECTIVE = [200, 25]     # [方位角, 仰角]（度）= plan.map.perspective
PAGE_W, PAGE_H = 16.0, 10.5 # 页面尺寸（cm）= plan.figure.page_cm
MARGIN = 1.5                # 页边距（cm）= plan.figure.page_margin_cm
STYLE = "b0.5c"             # b=竖柱；0.5c 是默认直径，数据第 4 列可覆盖
FILL = "+z"                 # +z = 用 z 值从 CPT 取色；固定色可写 "red"
CMAP = "turbo"              # FILL="+z" 时必填：内置色标名或 .cpt 路径
PEN = "0.3p,black"          # 柱边框；None = 不画
BASE_PEN = "0.5p,gray40"    # 底部参考面边框（basemap）
COLORBAR = True
CB_LABEL = "Value"
CB_POSITION = "JMR+jML+o0.25c/0c"   # 右侧竖直色标：JMR=图右中，jML=色标左中
CB_LENGTH = 4.5             # 色标长度（cm，竖直方向）
CB_WIDTH = 0.25             # 色标宽度（cm）
TITLE = ""
TITLE_PT = 10
# ========================================================================

PT_CM = 72 / 2.54
manifest = []


def compose(extra_shift=(0.0, 0.0), record=False, title=True):
    """画一遍整图；第一遍草稿只量包围盒，不写 steps、不画标题。"""
    ox, oy = MARGIN + extra_shift[0], MARGIN + extra_shift[1]
    fig = pygmt.Figure()
    pygmt.config(
        PS_MEDIA=f"{PAGE_W:g}cx{PAGE_H:g}c",
        MAP_FRAME_TYPE="plain",
        FONT_ANNOT_PRIMARY="8p,Helvetica,black",
        FONT_LABEL="8p,Helvetica,black",
    )
    # Reset GMT's one-inch first-plot inset, then draw page-level furniture
    # before any map projection is installed.
    fig.shift_origin(xshift="0c", yshift="0c")
    if TITLE and title:
        fig.text(x=PAGE_W / 2, y=PAGE_H - 0.5, text=TITLE,
                 region=[0, PAGE_W, 0, PAGE_H],
                 projection=f"X{PAGE_W:g}c/{PAGE_H:g}c",
                 font=f"{TITLE_PT}p,Helvetica-Bold,black",
                 justify="CT", no_clip=True)
    fig.shift_origin(xshift=f"{ox:g}c", yshift=f"{oy:g}c")

    def snap(idx, sid, kind):
        if not record:
            return
        name = f"{idx:02d}_{sid}.pdf"
        fig.savefig(STEPS / name, crop=False)
        manifest.append({"index": idx, "id": sid, "kind": kind, "file": name})

    view = dict(region=REGION, projection=PROJECTION,
                perspective=PERSPECTIVE, zsize=ZSIZE)

    # 1) 三维坐标框（先立底，柱子的位置才有参照）
    fig.basemap(frame=["af", "WSneZ"], **view)

    # 2) 柱子
    bar = dict(data=DATA, style=STYLE, fill=FILL, cmap=CMAP,
               frame=["af", "WSneZ"], **view)
    if PEN:
        bar["pen"] = PEN
    fig.plot3d(**bar)
    snap(1, "bars", "data")

    # 3) 色标：+w<长度>/<宽度>，竖直条的长度在前
    if COLORBAR:
        fig.colorbar(cmap=CMAP, frame=[f"af+l{CB_LABEL}"],
                     position=f"{CB_POSITION}+w{CB_LENGTH:g}c/{CB_WIDTH:g}c")
        snap(2, "colorbar", "element")
    return fig


def ink_bbox(pdf):
    """PDF 内容的包围盒（矢量 + 位图 + 文本），单位 pt。"""
    import pymupdf
    page = pymupdf.open(str(pdf))[0]
    rects = [pymupdf.Rect(d["rect"]) for d in page.get_drawings()]
    rects += [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    for block in page.get_text("dict")["blocks"]:
        if "bbox" in block:
            rects.append(pymupdf.Rect(block["bbox"]))
    if not rects:
        return None
    box = rects[0]
    for r in rects[1:]:
        box |= r
    return box


def fit_shift(pdf):
    """把 3D 内容整体居中；返回 (dx,dy) cm 与内容尺寸。"""
    box = ink_bbox(pdf)
    if box is None:
        return (0.0, 0.0), None
    w_cm, h_cm = box.width / PT_CM, box.height / PT_CM
    dx_cm = (PAGE_W - w_cm) / 2 - box.x0 / PT_CM
    dy_down_cm = (PAGE_H - h_cm) / 2 - box.y0 / PT_CM
    return (dx_cm, -dy_down_cm), (w_cm, h_cm)


_draft = OUT / ".draft.pdf"
compose(title=False).savefig(_draft, crop=False)
extra, size = fit_shift(_draft)
_draft.unlink()
if size:
    avail_w, avail_h = PAGE_W - 2 * MARGIN, PAGE_H - 2 * MARGIN
    if size[0] > avail_w + 0.05 or size[1] > avail_h + 0.05:
        print(f"WARNING: 3D content {size[0]:.1f}x{size[1]:.1f}cm exceeds "
              f"{avail_w:.1f}x{avail_h:.1f}cm content area; enlarge "
              f"figure.page_cm or reduce PROJECTION/ZSIZE", file=sys.stderr)

fig = compose(extra, record=True)

fig.savefig(OUT / "out.pdf", crop=False)
(OUT / "manifest.json").write_text(json.dumps({
    "plan": str(PLAN.resolve()),
    "final": str(OUT / "out.pdf"),
    "page_cm": [PAGE_W, PAGE_H],
    "steps_mode": "compact",
    "steps": manifest,
}, ensure_ascii=False, indent=2))
print("rendered", len(manifest), "steps ->", OUT / "out.pdf")
