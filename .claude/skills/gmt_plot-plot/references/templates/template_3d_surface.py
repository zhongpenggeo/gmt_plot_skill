#!/usr/bin/env python3
"""3D 地形/曲面模板：grdview（可选 drape 贴图）+ 色标。

适用：需要透视视角的地形、重力面、界面等三维曲面。结构化渲染器不发射
grdview，所以这类图走“模板路线”：复制本文件、改 CONFIG、照常跑完整契约。

使用：
    cp .../references/templates/template_3d_surface.py build/gmt_plot_hand.py
    # 编辑下面的 CONFIG
    python build/gmt_plot_hand.py
    python .../gmt_plot-verify/scripts/measure.py --manifest build/manifest.json

契约（与结构化路线一致）：
    plan.json          必需；render_mode="template"，用 map.perspective 代替
                       map.frame_cm（3D 坐标轴不是矩形，measure 会跳过 G2/D1）。
                       视角/遮挡这类要求写 acceptance check.type="visual"，
                       在 build/visual_check.md 里销号
    build/steps/*.pdf  每个逻辑层一张累积快照
    build/manifest.json / build/out.pdf（crop=False，页面坐标绝对）
"""
import json
import pathlib
import sys

import pygmt

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE                                  # 本文件放在 build/ 下
STEPS = OUT / "steps"
STEPS.mkdir(parents=True, exist_ok=True)
PLAN = OUT.parent / "plan.json"

if not PLAN.exists():
    sys.exit(f"{PLAN} 不存在：先写最小 plan.json（见 docstring），再运行本模板")
plan = json.loads(PLAN.read_text())
if plan.get("render_mode") not in (None, "template", "handwritten"):
    sys.exit(f"{PLAN}: render_mode={plan.get('render_mode')!r}，"
             "模板路线应为 'template'")

m = plan.get("map") if isinstance(plan.get("map"), dict) else {}
fig_plan = plan.get("figure") if isinstance(plan.get("figure"), dict) else {}

# ============================== CONFIG ==================================
# 每个参数都可直接改；改完重跑脚本即可，不需要动下面的渲染代码。
GRID = "relief.nc"          # 地形/曲面网格（NetCDF 或 GMT 可读栅格）
DRAPE = None                # 贴图网格（drape）；None = 只按高程着色。
                            # 给路径时，曲面颜色来自该网格（如坡度、重力、影像）
CPT = "geo"                 # 高程色标：内置名（geo/turbo/...）或 .cpt 路径
REGION = m.get("region")    # [xmin,xmax,ymin,ymax,zmin,zmax]；None = 用网格范围
                            # z 范围要覆盖真实高程，否则曲面会被裁掉
PROJECTION = "X9c/6c"       # 平面脚印宽/高（cm）；透视后整体约 12–13cm 宽
ZSIZE = "3.5c"              # 垂直轴长度（cm）；与 PROJECTION 一起决定夸张度
PERSPECTIVE = m.get("perspective", [200, 30])   # [方位角, 仰角]（度）
SURFTYPE = "s"              # s=面, m=网格线, i=影像；"sm" 可叠加
SHADING = True              # 光照晕渲；False 时曲面更平但颜色更纯
MESH_PEN = None             # 网格线画笔，如 "0.2p,gray50"；None = 不画
COLORBAR = True             # 是否画色标
CB_LABEL = "Elevation (m)"  # 色标标题
CB_POSITION = "JMR+jML+o0.25c/0c"   # 右侧竖直色标：JMR=图右中，jML=色标左中
CB_LENGTH = 5.0             # 色标长度（cm，竖直方向）
CB_WIDTH = 0.25             # 色标宽度（cm）
TITLE = ""                  # 图标题；空字符串 = 不画
TITLE_PT = 10               # 标题字号（pt）；同时写进 figure.font_sizes 可免 T1 警告
# ========================================================================

PAGE_W, PAGE_H = 16.0, 10.5         # 3D 视图 + 色标比二维图框大，页面留足余量
if fig_plan.get("page_cm"):
    PAGE_W, PAGE_H = (float(v) for v in fig_plan["page_cm"])
MARGIN = float(fig_plan.get("page_margin_cm", 1.5))

PT_CM = 72 / 2.54
manifest = []


def compose(extra_shift=(0.0, 0.0), record=False, title=True):
    """画一遍整图，返回 Figure。

    extra_shift 是自动居中算出的额外位移（cm）。record=True 时写逐步快照；
    第一遍草稿只用来量内容包围盒，不写 steps、也不画标题（标题贴页顶，
    会把包围盒钉在顶部，干扰居中）。
    """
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
        """累积快照：step k 减去 k-1 就是该层新画的内容。"""
        if not record:
            return
        name = f"{idx:02d}_{sid}.pdf"
        fig.savefig(STEPS / name, crop=False)
        manifest.append({"index": idx, "id": sid, "kind": kind, "file": name})

    # 3D 视图的公共参数，避免每层重复。
    view = dict(region=REGION, projection=PROJECTION,
                perspective=PERSPECTIVE, zsize=ZSIZE)

    # 1) 曲面（有 DRAPE 时是“贴图曲面”，否则按 GRID 高程着色）
    surface = dict(cmap=CPT, surftype=SURFTYPE, shading=SHADING,
                   frame=["af", "WSneZ"], **view)
    if MESH_PEN:
        surface["mesh_pen"] = MESH_PEN
    if DRAPE:
        fig.grdview(grid=GRID, drape_grid=DRAPE, **surface)
    else:
        fig.grdview(grid=GRID, **surface)
    snap(1, "surface", "data")

    # 2) 色标：+w<长度>/<宽度>，竖直条的长度在前
    if COLORBAR:
        fig.colorbar(cmap=CPT, frame=[f"af+l{CB_LABEL}"],
                     position=f"{CB_POSITION}+w{CB_LENGTH:g}c/{CB_WIDTH:g}c")
        snap(2, "colorbar", "element")

    # 3) 标题（可选）
    if TITLE and title:
        fig.text(x=PAGE_W / 2 - ox, y=PAGE_H - oy - 0.2,
                 text=TITLE, font=f"{TITLE_PT}p,Helvetica-Bold,black",
                 justify="CT", no_clip=True)
        snap(3, "title", "text")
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


# 3D 投影的包围盒随视角变化，先画一张草稿量出来，再整体居中重画。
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

# ---------------------------------------------------------------- output
fig.savefig(OUT / "out.pdf", crop=False)
(OUT / "manifest.json").write_text(json.dumps({
    "plan": str(PLAN.resolve()),
    "final": str(OUT / "out.pdf"),
    "page_cm": [PAGE_W, PAGE_H],
    "steps": manifest,
}, ensure_ascii=False, indent=2))
print("rendered", len(manifest), "steps ->", OUT / "out.pdf")