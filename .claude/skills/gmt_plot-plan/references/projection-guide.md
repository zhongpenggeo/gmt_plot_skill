# 投影选择速查（写 `map.projection` 前先看）

来源：GMT 6.7 官方 Map Projections（`-J` 语法）、GMT 中文手册「如何选择地图投影」、
Projection Wizard 的选择树（Snyder 1987；Šavrič et al. 2016）。
**本文每一条 projection 字符串都在本机 GMT 6.7.0 + PyGMT 0.19 上实际渲染过**
（2026-12-24）。新增一行前先跑一次：

```python
import pygmt
pygmt.Figure().basemap(region=[...], projection="N12c", frame="af")
```

plan 里的 `map.projection` 与 PyGMT 的 `projection=` 完全相同，**不写 `-J`**；
换成 bash 时在前面补 `-J`（`N12c` → `-JN12c`）。

## 1. 先确定“要保什么”

| 优先保 | 投影族 | GMT 代码 | 典型场景 |
|---|---|---|---|
| 形状（等角） | Mercator、横轴 Mercator、Lambert 等角圆锥 | `M` `T` `L` | 海图/导航、中纬东西向大洲、南北狭长区域 |
| 面积（等面积） | Albers、Lambert 方位等面积、Mollweide、Eckert | `B` `A` `W` `K` | 专题统计、密度、资源分布 |
| 距离（等距） | 方位等距、等距圆柱、等距圆锥 | `E` `Q` `D` | 以某点为中心的辐射/距离带 |
| 方位 | 立体、正交、Lambert 方位等面积 | `S` `G` `A` | 极区、半球、从太空看地球 |
| 折中（全球） | Robinson、Winkel Tripel、Hammer | `N` `R` `H` | **全球专题的默认选择** |

一句话：**全球专题不要用 Mercator**；等角图不要拿来比面积；等面积图不要拿来量距离。

## 2. 范围 → 投影

| 判定条件（经纬度范围） | 首选 | 备选 | 不要用 / 注意 |
|---|---|---|---|
| 全球：经度跨度 ≥ 330° | `N`（Robinson）、`W`（Mollweide） | `R`（Winkel）、`K`（Eckert）、`H`、`I`、`V` | `M/Q/C/Y/T/U` 高纬变形急剧 |
| 半球：经度跨度 170–330° | `E`（方位等距）、`S`（立体）、`G`（正交） | `N`、`W` | `M/Q/C/Y` 边缘拉伸严重 |
| 低纬东西向：纬度跨度 < 60°，经度跨度大 | `M`（Mercator）、`Q`（等距圆柱） | `C`（Cassini，窄条） | 纬度接近 ±70° 时换投影 |
| 中纬（30–60°）东西向 | `B`（Albers）、`L`（Lambert 等角）、`D`（等距圆锥） | `A` | 纬差大时经线明显收敛，属正常 |
| 极区：纬度含 60–90° 或 −90–−60°，经度近全球 | `S`（极射赤平）、`G`（正交） | `E`、`A` | `M/Q/C/Y/B/L` 不适合绕极 |
| 小区域（< 10⁶ km²） | `T`（横轴 Mercator，南北狭长） | `U`（UTM，分带） | 跨带时用 `T` |
| 倾斜构造带：长轴与经纬网斜交 | `O`（斜轴 Mercator，`Oa<lon0>/<lat0>/<azimuth>/<width>`） | 先旋转数据再用 `X` | 需要指北针（preflight R7） |
| 南北狭长（如南美、日本） | `T`（`T<lon0>/<width>`）、`U`（`U<zone>/<width>`） | `C` | 经度跨度大时 `T` 两端变形快 |

高纬约束：`|lat| > 70°` 不要用 `M/Q/Y`（纵向拉伸按 1/cos lat 增长）；
UTM（`U`）只在 84°N–80°S 内有定义；圆锥投影（`B/L/D`）的两个标准纬线必须
`lat1 < lat2` 且落在制图区内。

## 3. 常见区域（全部实测）

| 区域 | `region` | projection | 说明 |
|---|---|---|---|
| 全球 | `[-180,180,-80,80]` | `N12c` | Robinson，全球专题首选 |
| 全球（等面积） | `[-180,180,-80,80]` | `W12c` | Mollweide，面积守恒 |
| 东半球 | `[-180,0,-90,90]` | `E90/0/12c` | 方位等距，中心 90°E |
| 东亚 | `[70,150,0,60]` | `L105/25/20/50/12c` | Lambert 等角圆锥 |
| 中国 | `[73,135,18,54]` | `B105/25/25/47/12c` | Albers（中国常用等面积） |
| 南海 | `[105,125,0,25]` | `M115/12c` | 低纬 Mercator 足够 |
| 青藏高原 | `[75,105,25,40]` | `L90/25/30/40/12c` | 中纬东西向 |
| 北极 | `[-180,180,60,90]` | `S0/90/12c` | 极射赤平 |
| 南极 | `[-180,180,-90,-60]` | `S0/-90/12c` | 同上，中心 −90° |
| 斜向海岭 | `[40,90,-10,40]` | `Oa65/15/45/12c` | 斜轴 Mercator，方位角 45° |
| 南美 | `[-85,-35,-55,12]` | `T-60/12c` | 南北狭长 |
| 日本 | `[128,146,30,46]` | `T137/12c` | 或以 `U54/12c` 按 UTM 54 带 |
| 窄条（Cassini） | `[100,110,20,40]` | `C105/30/8c` | 南北向窄带 |

圆锥/斜轴参数顺序容易记错，按 GMT 语法表核对：

- `B|L|D<lon0>/<lat0>/<lat1>/<lat2>/<width>`（Albers / Lambert 等角 / 等距圆锥）
- `Oa<lon0>/<lat0>/<azimuth>/<width>`（斜轴 Mercator，另有 `Ob`/`Oc` 定义）
- `S<lon0>/<lat0>/<width>`（立体；极区也可用 `S<slat>/<width>`）
- `E<lon0>/<lat0>/<width>`、`G<lon0>/<lat0>/<width>`（方位等距 / 正交）

**斜轴 Mercator（`Oa`）的 plan 写法**：
- `render_mode` 用 `"structured"`，`map.oblique: true`，投影写
  `"Oa<lon0>/<lat0>/<azimuth>/<width>c"`；渲染器默认直接用 GMT 原生
  `-Rwest/south/east/north+r` + `Oa` 绘制，网格铺满矩形框；
- `map.frame_cm` 写目标图框尺寸；渲染器会在 plan 方位角 ±10° 内微调，
  使原生框高匹配 `frame_cm`。生成脚本中可能出现 1–3° 的方位角修正；
- 四角显示 20–30°N 之外的数据是正常的：矩形框的角本来就落在名义经纬度框
  外，真实网格通常覆盖得到；不要把角裁白；
- 只有原生框匹配不了尺寸时才回退到重采样兜底（自动发生）；**不要显式写
  `map.oblique_mode: "resample"` 去裁白四角**——native 能匹配时该值会被忽略，
  重采样只用于 native 失败的情况，`map.graticule` 也只在那时生效；
- 不要手写 `plot.py` 取负坐标或 `grat_*.txt` 修方向：native 由 GMT 保证
  **东在右、北在上**，重采样由 `OBLIQUE_FLIP` 处理；
- 斜轴/极射还必须声明 `northarrow.on = true`（R7 FAIL），且 plan 至少要有
  一个 `grdimage`/`grdview` 图层（R25 会抓“只有色标的空图”）；
- **`map.region` 始终写经纬度 W/E/S/N 顺序，不要自己拼 `+r`。** 渲染器会把
  它转成 W/S/E/N + `+r`：`-R160/20/220/30+r` 是左下/右上角；写成
  `-R160/220/20/30+r` 会报 `South is outside -90 to +90 degree range`；
- 南半球/跨赤道优先用大写 `OA`（小写 `Oa` 强制北半球极点）；
- 代码配方、`-R`/`+r` 语义与最小验证命令见
  `../../gmt_plot-plot/references/oblique-mercator.md` §1.1；
  参数查不到时按 `../../gmt_plot-pipeline/references/help-lookup.md` 查
  `gmt psbasemap -?` 的 `-J` 与 `-R` 两节。

## 4. preflight R21 能提醒什么

R21 只看“范围 + 投影族”的明显冲突，全部是 **WARN**：

- 全球（经度跨度 ≥ 330°）用了 `M/Q/C/Y/T/U`；
- 半球（170–330°）用了 `M/Q/C/Y/T/U`；
- 极区（纬度含 60–90° 且经度近全球）没用 `A/E/G/S/P`；
- `|lat| > 70°` 用了 `M/Q/Y`；
- 声明了 `map.oblique: true` 却不是 `-JO`；
- `map.projection` 解析不出投影代码（这一条是 **FAIL**）。

它判断不了：期刊/审稿人的具体偏好、区域官方投影（高斯-克吕格、UTM 分带、
1:100 万兰勃特）、数据本身是否适合该投影。这些写进 `map.projection_note`：

```json
"map": {"region": [73, 135, 18, 54], "projection": "M105/12c",
        "projection_note": "按审稿人要求沿用 Mercator，与图 2 保持一致",
        "frame_cm": [12.0, 9.0]}
```

写了 `projection_note` 后 R21 的版式提醒全部静默（解析失败的 FAIL 仍保留）。

## 5. 来源

- GMT 6.7 Map Projections: https://docs.generic-mapping-tools.org/6.7/reference/map-projections.html
- GMT 中文手册·如何选择地图投影: https://docs.gmt-china.org/latest/tutorial/projection
- Projection Wizard: https://projectionwizard.org
- Snyder, USGS PP 1395: https://pubs.usgs.gov/publication/pp1395
- PyGMT 投影示例: https://www.pygmt.org/latest/projections/
