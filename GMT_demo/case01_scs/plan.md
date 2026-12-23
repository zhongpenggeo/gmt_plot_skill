# 绘图计划：中国南海 etopo1 地形图

> 本文件由 `plan.json` 渲染而来（人读版）。机器可读的位置、尺寸、字号都在 plan.json 里；
> 两者不一致时以 plan.json 为准。

## 1. 需求概述

绘制中国南海及邻区（105°E–122°E，2°N–23°N）地形图：
- etopo1 色标（-8000/9000 m，500 m 间隔）
- 地形阴影（西北光源，强度 0.6）
- 竖直色标，放主图框右侧外
- 海岸线 + 国界
- 陆地白色掩膜

## 2. 参考来源

- 本地案例：`test/regional_relief`（grdimage + shading + 自定义 CPT 区间）
- 网络脚本：`reference_plot_1.sh`（zhongpenggeo 2018）
  — `grdgradient -A135 -Nt` + `grdimage -I` 的阴影叠加思路；本计划改为 PyGMT 的
  `shading="+a135+nt0.6"`，由 GMT 内部算梯度，不再生成中间 .grd

## 3. 数据

| 数据 | 来源 | 说明 |
|------|------|------|
| 地形 `relief_scs_05m.grd` | `@earth_relief_05m` 裁剪 | 样例数据在 `test/scs_relief/`；本目录 plan 按远程数据写 |
| 海岸线/国界 | GSHHG + DCW（GMT 内置） | `fig.coast` 直接调用 |
| 色标 etopo1 | GMT 内置 CPT | plan 里以 `{"base","range"}` 声明 |

## 4. 图件参数

- 投影：墨卡托 `M14c`，图框 14.00 × 17.83 cm
- 区域：105/122/2/23
- 字体：基准 9pt，标题 12pt
- 边框：`af` + `WSne`，标题 "South China Sea and Adjacent Topography"
- 输出：`build/out.pdf`（未裁边）+ 逐模块快照

## 5. 图层

1. `relief`：grdimage，etopo1 CPT，`shading="+a135+nt0.6"`
2. `coast`：海岸线 0.5p、一级国界 0.5p、陆地填白

## 6. 修饰元素

| 元素 | anchor | offset_cm | size_cm | 说明 |
|------|--------|-----------|---------|------|
| 色标 `colorbar_elev` | BR | [0.9, 0.4] | [0.3, 11.0] | 竖排，图框右侧外；长边约为图框高的 62% |
| 比例尺 `scalebar` | BL | [0.8, 0.8] | [3.4, 0.4] | 500 km，图框左下角内 |

- 色标在图框外，offset 是**色标右边缘**相对图框右边缘的距离；色标左边缘到图框的净距 = 0.9 - 0.3 = 0.6 cm（preflight R3 要求 ≥0.47）
- 比例尺 500 km / 图幅东西跨度约 1846 km ≈ 27%，在 R6 的 20–40% 合格区

## 7. 冲突检查

- 色标在图框外，不压数据
- 比例尺在左下角陆架区，preflight / D1 均通过
- 图框自动生成的经纬度标注不会与标题重叠

## 8. 注意事项

- 陆地白色掩膜靠 `coast` 的 `land="white"`，必须在 grdimage 之后
- DCW 国界与国家标准地图有差异；正式出版应改用 CN-border
- 旧的 `gmt_plot.sh` 保留作对照，不再执行（Bash 下模块失败仍返回 0）