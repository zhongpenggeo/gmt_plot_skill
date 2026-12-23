#!/bin/bash
# 旧版 Bash 实现，仅作对照，不再执行（主链路：plan.json + render_figure.py）。
# 注意：bash 下模块失败仍返回 0，坏图会被当成功；PyGMT 才会抛异常。
# 中国南海 etopo1 地形图（按 plan.md）
set -e
export GMT_SESSION_NAME=scs_topo

gmt begin scs_topo pdf,png,ps
  gmt set PS_PAGE_ORIENTATION portrait
  gmt set FONT_TITLE 12p,Helvetica,black FONT_ANNOT_PRIMARY 9p,Helvetica,black

  # etopo1 色标
  gmt makecpt -Cetopo1 -T-8000/9000/500 -Z

  # 光照梯度（西北光源）
  gmt grdgradient relief_scs_05m.grd -A135 -Nt -Gshade_scs.grd

  # 地形 + 阴影
  gmt grdimage relief_scs_05m.grd -R105/122/2/23 -JM14c \
      -Cetopo1 -Ishade_scs.grd+b0.6 \
      -Baf -BWSen+t"South China Sea and Adjacent Topography"

  # 海岸线 + 国界 + 陆地白色掩膜
  gmt coast -R105/122/2/23 -JM14c -Df \
      -W0.5p,black -N1/0.5p,black -Gwhite \
      -Baf -BWSen

  # 竖直色标，锚定主图框右下角外侧
  gmt colorbar -Cetopo1 -DjBR+w7c/0.3c+o0.8c/0.4c \
      -Baf+l"Elevation (m)"

  # 比例尺，左下角
  gmt basemap -R105/122/2/23 -JM14c -LjBL+o0.8c/0.8c+w500k+f+u
gmt end