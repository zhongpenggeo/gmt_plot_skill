#!/usr/bin/env python3
"""3D 地形/曲面模板：grdview（可选 drape 贴图）+ 色标。

适用：需要透视视角的地形、重力面、界面等三维曲面。结构化渲染器不发射
grdview，所以这类图走“模板路线”：复制本文件、改 CONFIG、照常跑完整契约。

使用：
    cp .../references/templates/template_3d_surface.py build/plot.py
    # 编辑下面的 CONFIG
    python build/plot.py
    python .../gmt_plot-verify/scripts/measure.py --manifest build/manifest.json

契约（与结构化路线一致）：
    plan.json          流程必需；render_mode="template"，用 map.perspective 代替
                       map.frame_cm（3D 坐标轴不是矩形，measure 会跳过 G2/D1）。
                       视角/遮挡这类要求写 acceptance check.type="visual"，
                       在 build/visual_check.json 里逐项 PASS + evidence 销号。
                       注意：本脚本是交付物，运行时**不读** plan.json；下面的
                       CONFIG 必须与 plan 对齐，finalize --rerun 会删掉 plan 后
                       重跑本脚本
    build/steps/*.pdf  数据基线和色标的累积测量检查点
    build/manifest.json / build/out.pdf（crop=False，页面坐标绝对）
"""
import json
import math
import os
import pathlib
import subprocess
import sys

import pygmt

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE                                  # 本文件放在 build/ 下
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
# 每个参数都可直接改；改完重跑脚本即可，不需要动下面的渲染代码。
# 这些值与 plan.json 必须一致：脚本本身不读 plan。
GRID = "relief.nc"          # 地形/曲面网格（NetCDF 或 GMT 可读栅格）
DRAPE = None                # 贴图网格（drape）；None = 只按高程着色。
                            # 给路径时，曲面颜色来自该网格（如坡度、重力、影像）
RESAMPLE_MAX_CELLS = 120000 # GRID/DRAPE 各自超过该节点数时自动降采样；0 = 禁用。
                            # 高分辨率贴图最容易让 grdview 单次保存超过 2 分钟。
CPT = "geo"                 # 高程色标：内置名（geo/turbo/...）或 .cpt 路径
REGION = None               # [xmin,xmax,ymin,ymax,zmin,zmax]；None = 用网格范围
                            # z 范围要覆盖真实高程，否则曲面会被裁掉
PROJECTION = "X9c/6c"       # 平面脚印宽/高（cm）；透视后整体约 12–13cm 宽
ZSIZE = "3.5c"              # 垂直轴长度（cm）；与 PROJECTION 一起决定夸张度
PERSPECTIVE = [200, 30]     # [方位角, 仰角]（度）= plan.map.perspective
PAGE_W, PAGE_H = 16.0, 10.5 # 页面尺寸（cm）= plan.figure.page_cm
MARGIN = 1.5                # 页边距（cm）= plan.figure.page_margin_cm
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

PT_CM = 72 / 2.54
manifest = []
WORK = OUT / "work"


def _grid_info(path):
    """Return (xmin,xmax,ymin,ymax,incx,incy,ncols,nrows) via grdinfo -Cn."""
    r = subprocess.run(["gmt", "grdinfo", "-Cn", str(path)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"grdinfo failed for {path}: {r.stderr.strip()}")
    fields = r.stdout.split()
    return (*(float(v) for v in fields[:4]),
            float(fields[6]), float(fields[7]),
            int(fields[8]), int(fields[9]))


def limit_grid(path, max_cells):
    """Downsample a grid before grdview when it would emit too many 3D tiles."""
    if not path or max_cells <= 0:
        return path
    xmin, xmax, ymin, ymax, incx, incy, ncols, nrows = _grid_info(path)
    if ncols * nrows <= max_cells:
        return path
    scale = math.sqrt((ncols * nrows) / max_cells)
    out_cols = max(2, int(ncols / scale))
    out_rows = max(2, int(nrows / scale))
    WORK.mkdir(parents=True, exist_ok=True)
    out = WORK / f"{pathlib.Path(path).stem}_{out_cols}x{out_rows}.nc"
    if not out.exists():
        region = REGION[:4] if REGION else (xmin, xmax, ymin, ymax)
        r = subprocess.run([
            "gmt", "grdsample", str(path),
            f"-R{region[0]}/{region[1]}/{region[2]}/{region[3]}",
            f"-I{incx * scale:.10g}/{incy * scale:.10g}",
            f"-G{out}",
        ], capture_output=True, text=True)
        if r.returncode != 0:
            print(f"WARNING: grdsample failed for {path}: {r.stderr.strip()}",
                  file=sys.stderr)
            return path
    print(f"resampled {path}: {ncols}x{nrows} -> {out_cols}x{out_rows} ({out})")
    return str(out)


def compose(extra_shift=(0.0, 0.0), record=False, title=True):
    """画一遍整图，返回 Figure。

    extra_shift 是自动居中算出的额外位移（cm）。record=True 时写测量检查点；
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
        """累积检查点：step k 减去 k-1 就是该检查点新画的内容。"""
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
# 草稿和正式图都会执行 grdview；先把 GRID/DRAPE 压到可控规模，避免高分辨率
# 贴图让每次 savefig 都超时。若用户只关心视觉验收，可继续调低该阈值。
GRID = limit_grid(GRID, RESAMPLE_MAX_CELLS)
DRAPE = limit_grid(DRAPE, RESAMPLE_MAX_CELLS)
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
    "steps_mode": "compact",
    "steps": manifest,
}, ensure_ascii=False, indent=2))
print("rendered", len(manifest), "steps ->", OUT / "out.pdf")
