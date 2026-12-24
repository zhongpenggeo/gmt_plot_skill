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

m = plan.get("map") if isinstance(plan.get("map"), dict) else {}
fig_plan = plan.get("figure") if isinstance(plan.get("figure"), dict) else {}

# ============================== CONFIG ==================================
DATA = "bars.txt"           # 4 列：x y z width（见 docstring）
REGION = [0, 10, 0, 10, 0, 10]   # [xmin,xmax,ymin,ymax,zmin,zmax]；zmin 通常是 0
PROJECTION = "X8c/6c"       # 平面脚印（cm）；透视 + 色标后整体约 11cm 宽
ZSIZE = "3.5c"              # 垂直轴长度（cm）
PERSPECTIVE = m.get("perspective", [200, 25])   # [方位角, 仰角]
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

PAGE_W, PAGE_H = 16.0, 10.5         # 3D 视图 + 色标比二维图框大，页面留足余量
if fig_plan.get("page_cm"):
    PAGE_W, PAGE_H = (float(v) for v in fig_plan["page_cm"])
MARGIN = float(fig_plan.get("page_margin_cm", 1.5))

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
    snap(1, "frame3d", "frame")

    # 2) 柱子
    bar = dict(data=DATA, style=STYLE, fill=FILL, cmap=CMAP,
               frame=["af", "WSneZ"], **view)
    if PEN:
        bar["pen"] = PEN
    fig.plot3d(**bar)
    snap(2, "bars", "data")

    # 3) 色标：+w<长度>/<宽度>，竖直条的长度在前
    if COLORBAR:
        fig.colorbar(cmap=CMAP, frame=[f"af+l{CB_LABEL}"],
                     position=f"{CB_POSITION}+w{CB_LENGTH:g}c/{CB_WIDTH:g}c")
        snap(3, "colorbar", "element")

    if TITLE and title:
        fig.text(x=PAGE_W / 2 - ox, y=PAGE_H - oy - 0.2,
                 text=TITLE, font=f"{TITLE_PT}p,Helvetica-Bold,black",
                 justify="CT", no_clip=True)
        snap(4, "title", "text")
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
    "steps": manifest,
}, ensure_ascii=False, indent=2))
print("rendered", len(manifest), "steps ->", OUT / "out.pdf")