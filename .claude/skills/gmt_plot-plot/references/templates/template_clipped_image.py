#!/usr/bin/env python3
"""裁剪/掩膜栅格图模板：栅格 + 海岸线 + 陆地/多边形掩膜 + 顶部色标。

适用：地形/重力/遥感栅格只保留陆地或某个多边形区域，再叠加灰度地形、
海岸线、比例尺和说明框。掩膜用 ``pygmt.grdmask``/``grdlandmask`` 生成，
再用 ``gmt grdmath`` 把区域外设为 NaN；不需要 GMT 的 PS 裁剪状态，因而
色标、标题、说明框都能在掩膜之外正常绘制。

面板几何由 CONFIG 决定，必须与 plan.json 一致：

    "map": {"region": [...], "frame_cm": [10.0, 7.0]}
    "figure": {"page_cm": [15.0, 11.0], "page_margin_cm": 1.5}

本脚本不读 plan.json；finalize --rerun 会删掉 plan 后重跑。

使用：复制到 build/plot.py，改 CONFIG，运行，再跑 measure。
"""
import json
import os
import pathlib
import subprocess
import sys

import pygmt
from pygmt.params import Position

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE
# 数据路径相对工作区根目录；这也避免 GMT 长绝对输入路径崩溃。
ROOT = OUT.parent
os.chdir(ROOT)
STEPS = OUT / "steps"
STEPS.mkdir(parents=True, exist_ok=True)
PLAN = OUT.parent / "plan.json"             # 只写入 manifest，不在运行时读取

# ============================== CONFIG ==================================
# 这些值与 plan.json 必须一致：脚本本身不读 plan。
REGION = [-10, 10, 30, 45]            # = plan.map.region
FRAME_W, FRAME_H = 10.0, 7.0          # 地图框（cm）= plan.map.frame_cm
PROJECTION = f"X{FRAME_W:g}c/{FRAME_H:g}c"   # 或 "M10c" 等
PAGE_W, PAGE_H = 15.0, 11.0           # = plan.figure.page_cm
MARGIN = 1.5                          # 页边距（cm）
GRID = "topo.nc"                      # 主栅格；None = 只画海岸/边框
CMAP = "geo"                          # 主栅格色标
GRID_SHADE = True                     # 地形阴影
OVERLAY_GRID = None                   # 例如 "topo_gray.nc"；叠在主栅格上
OVERLAY_CMAP = "gray"
OVERLAY_TRANSPARENCY = 35             # 叠层透明度（%）
COAST = {"shorelines": "0.5p,black", "resolution": "high"}
LAND_ONLY = True                      # True 用海岸线陆地掩膜；False 用 CLIP_POLY
CLIP_POLY = None                      # 多边形文件（> 开头），LAND_ONLY=False 时用
MASK_SPACING = None                   # 默认取主栅格间距；也可写 "1m"
BASEMAP_FRAME = ["af", "WSne"]
TITLE = ""                            # 整图标题；空 = 不画
TITLE_PT = 10
COLORBAR = True                       # 顶部横向色标
CB_LENGTH, CB_WIDTH = 8.0, 0.35       # cm
CB_FRAME = ["a1000", "+lElevation (m)"]
CB_NAN = True
CB_H = True                           # 关掉 GMT 6.5+ 色标字号自动缩放
NOTE = ""                             # 说明框文字；空 = 不画
NOTE_POS = "BL"                       # 相对地图框：TL/TR/BL/BR
NOTE_OFFSET = ["0.35c", "0.35c"]
NOTE_PT = 7.5
MAP_SCALE = None                      # 例如 "jBL+w100k+o0.5c/0.5c+f8p"
# ========================================================================

pygmt.config(
    PS_MEDIA=f"{PAGE_W:g}cx{PAGE_H:g}c",
    MAP_FRAME_TYPE="plain",
    FONT_ANNOT_PRIMARY="8p,Helvetica,black",
    FONT_LABEL="8p,Helvetica,black",
    FONT_TITLE=f"{TITLE_PT}p,Helvetica-Bold,black",
)

fig = pygmt.Figure()
# Reset GMT's one-inch first-plot inset before using page coordinates.
fig.shift_origin(xshift="0c", yshift="0c")

manifest = []


def snap(idx, sid, kind):
    name = f"{idx:02d}_{sid}.pdf"
    fig.savefig(STEPS / name, crop=False)
    manifest.append({"index": idx, "id": sid, "kind": kind, "file": name})


def page_text(x, y, text, **kw):
    fig.text(x=x, y=y, text=text, region=[0, PAGE_W, 0, PAGE_H],
             projection=f"X{PAGE_W:g}c/{PAGE_H:g}c", no_clip=True, **kw)


def run_gmt(*args):
    """Run a GMT module; CLI is stable across PyGMT versions lacking wrappers."""
    cmd = ["gmt", *map(str, args)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(cmd)} failed:\n{r.stderr[-800:]}")


def masked_grid(src, mask, dst):
    """Multiply src by a 1/NaN mask; outside becomes NaN, not a clipped canvas."""
    run_gmt("grdmath", src, mask, "MUL", "=", dst)
    return dst


def grid_spacing(path):
    """Read x/y increment from grdinfo so the mask has the same grid size."""
    fields = subprocess.check_output(
        ["gmt", "grdinfo", "-C", str(path)], text=True).split()
    return f"{fields[7]}/{fields[8]}"


def grid_signature(path):
    """Region + registration + increments; two grids must match to MUL."""
    fields = subprocess.check_output(
        ["gmt", "grdinfo", "-C", str(path)], text=True).split()
    return (*fields[1:5], fields[7], fields[8])


def make_mask():
    spacing = MASK_SPACING or grid_spacing(GRID)
    if LAND_ONLY:
        mask = OUT / "clip_land_mask.nc"
        pygmt.grdlandmask(region=REGION, spacing=spacing,
                          mask_values=[1, 0], resolution="high",
                          outgrid=str(mask))
        return mask
    if CLIP_POLY:
        mask = OUT / "clip_poly_mask.nc"
        pygmt.grdmask(data=CLIP_POLY, region=REGION, spacing=spacing,
                      inside=1, outside="NaN", outgrid=str(mask))
        return mask
    return None


# ---------------------------------------------------------------- page title
if TITLE:
    page_text(PAGE_W / 2, PAGE_H - 0.55, TITLE, justify="CT")
    snap(len(manifest) + 1, "title", "text")

# ---------------------------------------------------------------- map
fig.shift_origin(xshift=f"{MARGIN:g}c", yshift=f"{MARGIN:g}c")
base = dict(region=REGION, projection=PROJECTION)
fig.basemap(frame=BASEMAP_FRAME, **base)
snap(len(manifest) + 1, "frame", "frame")

if GRID:
    clip_mask = make_mask() if (LAND_ONLY or CLIP_POLY) else None
    shown = GRID
    if clip_mask:
        shown = masked_grid(GRID, clip_mask, OUT / "clip_masked.nc")
    fig.grdimage(grid=shown, cmap=CMAP, shading=GRID_SHADE, **base)
    snap(len(manifest) + 1, "raster", "data")

    if OVERLAY_GRID:
        overlay = OVERLAY_GRID
        if clip_mask:
            if grid_signature(OVERLAY_GRID) != grid_signature(GRID):
                sys.exit("OVERLAY_GRID must use the same region/registration/"
                         "increment as GRID; otherwise the mask cannot be "
                         "multiplied. Resample it first.")
            overlay = masked_grid(OVERLAY_GRID, clip_mask,
                                  OUT / "clip_overlay.nc")
        fig.grdimage(grid=overlay, cmap=OVERLAY_CMAP,
                     transparency=OVERLAY_TRANSPARENCY, **base)
        snap(len(manifest) + 1, "overlay", "data")

if COAST:
    fig.coast(**base, **COAST)
    snap(len(manifest) + 1, "coast", "data")

# Draw the frame again so the image never covers the border/annotations.
fig.basemap(frame=BASEMAP_FRAME, **base)
snap(len(manifest) + 1, "frame_top", "frame")

if MAP_SCALE:
    fig.basemap(frame=BASEMAP_FRAME, map_scale=MAP_SCALE, **base)
    snap(len(manifest) + 1, "scale", "element")

# ---------------------------------------------------------------- colorbar
# Move the origin back to the page corner: shift_origin is relative, and
# Position(..., cstype="plotcoords") is measured from that lower-left origin.
if COLORBAR:
    fig.shift_origin(xshift=f"{-MARGIN:g}c", yshift=f"{-MARGIN:g}c")
    fig.colorbar(
        cmap=CMAP,
        position=Position((MARGIN + FRAME_W / 2, MARGIN + FRAME_H + 0.75),
                          cstype="plotcoords", anchor="BC"),
        length=f"{CB_LENGTH:g}c", width=f"{CB_WIDTH:g}c",
        orientation="horizontal", frame=CB_FRAME, nan=CB_NAN, H=CB_H,
    )
    snap(len(manifest) + 1, "colorbar", "element")

# ---------------------------------------------------------------- note box
# position= is relative to the current map frame, so this stays attached when
# the frame size or page margin changes.
if NOTE:
    # GMT wants a literal backslash-n for a line break; a real newline is
    # silently truncated after the first line.
    fig.text(position=NOTE_POS, offset=NOTE_OFFSET,
             text=NOTE.replace("\n", "\\n"),
             justify="BL", font=f"{NOTE_PT}p,Helvetica,black",
             fill="white", pen="0.6p,black",
             clearance="0.18c/0.12c", no_clip=True)
    snap(len(manifest) + 1, "note", "text")

fig.savefig(OUT / "out.pdf", crop=False)
(OUT / "manifest.json").write_text(json.dumps({
    "plan": str(PLAN.resolve()),
    "final": str(OUT / "out.pdf"),
    "page_cm": [PAGE_W, PAGE_H],
    "steps": manifest,
}, ensure_ascii=False, indent=2))
print("rendered", len(manifest), "steps ->", OUT / "out.pdf")