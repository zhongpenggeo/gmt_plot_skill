# 斜 Mercator（Hotine Oblique Mercator）版面

适用：需要把一张经纬度栅格旋转到某个方位角展示（例如夏威夷海山链、
转换断层走向、区域构造带），同时保留经纬网和四边注记。

## 0. 先走结构化渲染器（推荐）

plan 里写 `"projection": "Oa190/25.5/292/16c"`（或 `map.oblique: true`）后，
`render_figure.py` 会自动：

1. 在生成时采样区域边界，用 `gmt mapproject -JOa...` 算出投影平面上的矩形
   `x0/x1/y0/y1`，同时探测投影 x/y 轴相对东/北的符号，得到
   `OBLIQUE_FLIP=(sx, sy)`；`Oa` 的 x/y 可能指向西/南（例如
   `Oa190/25.5/292` 的原始网格是 180° 反向），显示坐标统一用
   `(sx*x, sy*y)`，保证**东在右、北在上**；
2. 在生成的 `build/plot.py` 里内置 `oblique_grid()`，用
   `mapproject -I`（投影坐标 → 经纬度）+ `grdtrack -N` 采样 + `xyz2grd` 把每个
   `grdimage` 网格重采样到该矩形。`-N` 保证每个输入点都有一行输出（网格外为
   NaN），否则 `grdtrack` 会丢点、采样行整体错位；投影包围盒的四个空角
   （在旋转区域之外）也会被显式置为 NaN，`COLOR_NAN='white'` 让它们留白；
3. 用 `-JX<宽>c/<高>c` 绘制，因此图框是标准矩形，measure G2 能量。
   重采样文件按源网格命名（`topo_oblique.nc`、`geoid_oblique.nc`），上下
   面板不会互相覆盖；
4. 自动画经纬网并标注**下边经度、左边纬度**（默认 10°/5°，大区域自动放宽）。
   顶部不标注，避免和标题/色标相撞。`map.graticule` 可覆盖
   `{"lon": 10, "lat": 5, "pen": "0.15p,gray55", "labels": true,
   "font": "8p,Helvetica,black"}`，或写 `false` 关闭。

注意：
- 目前只重采样 `grdimage`；`coast`/`plot`/`text`/`scalebar` 走手写投影坐标
  （preflight R24 会给 WARN）。先出网格首图，再按下面的手写配方补海岸线；
- 默认 `frame=["wsne"]` 只画矩形框；经纬网和框外标签由
  `oblique_graticule()` 负责，不要再手写 `grat_*.txt` 或改 `plot.py` 的
  坐标符号；
- `map.frame_cm` 的高宽要接近投影后的长宽比，否则 `-JX` 会把图拉伸
  （渲染器会在偏差 >2% 时打印 WARN，`frame_cm` 应按实际投影范围重算）。

下面的手写配方是渲染器覆盖不到的场景（海岸线、特殊经纬网样式、手工注记）的兜底。

## 1. 投影字符串

GMT 的 Hotine 斜 Mercator：

```text
-JOa<lon0>/<lat0>/<azimuth>/<width>
```

- `lon0/lat0`：投影中心；`azimuth`：投影平面内 x 轴相对北的方位角（度）。
- `width`：图框长边宽度（cm），例如 `16c`；高度由区域长宽比决定。
- PyGMT 直接写 `projection="Oa190/25.5/292/16c"`。
- 中心经度用 0–360 还是 -180–180 必须和输入数据一致；案例 11 用
  `190E`，区域写成 `[160, 220, 20, 30]`，不要混用 `-170`。

### 1.1 帮助里最容易漏掉的三句话

`gmt psbasemap -?` 的 `-J` 段和 `-R` 段必须一起读（见
`../../gmt_plot-pipeline/references/help-lookup.md`）：

- **地理区域不要加 `+r`。** `-R160/220/20/30` 是经纬度框，GMT 会把它投影成
  旋转四边形。`+r` 表示 `-R` 给的是**斜坐标平面上矩形的左下/右上角**，不是
  经纬度；实测 `-R160/220/20/30+r` 报
  `South is outside -90 to +90 degree range`。只有已经拿到投影平面坐标时才用
  `+r`（例如渲染器的 `-R<x0>/<x1>/<y0>/<y1>`）。
- **小写 `Oa` 强制北半球极点，大写 `OA` 不强制。** 帮助原文：
  “Uppercase A|B|C removes enforcement of a northern hemisphere pole.”
  南半球或跨赤道的斜投影优先试大写。
- **`+v` 把斜赤道放到 y 轴**（默认 x 轴），只改朝向，不改变区域含义。

最小验证（只回答“这个投影/区域能否成立”，不生成交付图）：

```bash
gmt psbasemap -R160/220/20/30 -JOa190/25.5/292/16c -Baf -P -Vd \
    >/dev/null 2>build/proto/oa_check.log
grep -E 'Map scale|WxH|ERROR' build/proto/oa_check.log
# 实测：Map scale is 2084.91 km per cm，无 ERROR；输出是旋转图框。
```

要矩形图框时不要靠 `+r` 猜经纬度；按 §0 的做法用 `mapproject` 求投影包围盒，
再用 `-R<x0>/<x1>/<y0>/<y1>` + `-JX` 绘制。

## 2. 两种落版方式

### A. 直接在地理坐标上画（省事，但图框是斜的）

```python
fig.basemap(region=[160, 220, 20, 30],
            projection="Oa190/25.5/292/16c",
            frame=["af", "WESN"])
fig.grdimage(grid="topo.nc", cmap="geo", shading=True)
fig.coast(shorelines="0.4p,black")
```

`WESN` 四个大写字母表示四边都画注记；`WSne` 只注记左/下。斜投影的
上/右边界是斜的，GMT 的自动注记可能很稀，必要时手工补经纬网。

### B. 先把栅格重投影成 XY 矩形（推荐交付）

案例 11 的做法：用斜 Mercator 正变换把每个格点投到平面，重采样成
`X`/`Y`（km）栅格，再用普通 `-JX` 画。好处是：

- 图框是标准矩形，`plan.map.frame_cm` 与 measure G2 的矩形检测完全一致；
- 色标、比例尺、说明框都按页面坐标放，不受曲面边界影响；
- 经纬网可以按需要逐条画，密度可控。

核心步骤：

```python
# 1) 把区域边界投到平面，得到投影后的 x/y 范围 X0/X1/Y0/Y1
# 2) 在 (X0..X1, Y0..Y1) 上建规则网格，反变换回经纬度，采样原栅格
# 3) gmt xyz2grd ... -R<X0>/<X1>/<Y0>/<Y1> -I<nx>+/<ny>+ -Gproj.nc
# 4) fig.grdimage(grid="proj.nc", region=[X0,X1,Y0,Y1],
#                 projection="X16c/8.63c")
```

正/反变换公式（与 GMT `-JOa` 等价，可直接复用案例 11 的 `fwd/inv`）：

```text
c  = 单位向量(lon0, lat0)
e  = (-sin lon0, cos lon0, 0)
n  = (-sin lat0 cos lon0, -sin lat0 sin lon0, cos lat0)
r1 = cos(az) n + sin(az) e          # 投影平面 x 轴
r3 = r1 × c
r2 = r3 × r1
fwd: X = R * atan2(v·r2, v·r1)
     Y = R * ln(tan(pi/4 + phi/2))
```

反变换把平面点转回球面，再双线性采样原栅格。重采样网格的
`nx/ny` 要按投影后长宽比取，避免把图拉变形。

## 3. 四边经纬网与注记

结构化渲染器已经内置 `oblique_graticule()`：它按 `map.graticule` 的间隔
投影经纬线、裁到图框内，并在下边标经度、左边标纬度。**先检查默认效果**；
只有要改间隔/线型/特殊注记时才用下面的手写配方。

手写配方（兜底）如下。矩形化之后，经纬网不会自动出现，需要手工画：

```python
for lon in range(160, 221, 10):
    lat = np.linspace(3, 47, 160)
    x, y = fwd(np.full_like(lat, lon), lat)
    fig.plot(x=x, y=y, pen="0.25p,gray55,-",
             region=REGION_XY, projection=PROJ_XY)

for lat in range(20, 31, 5):
    lon = np.linspace(150, 230, 200)
    x, y = fwd(lon, np.full_like(lon, lat))
    fig.plot(x=x, y=y, pen="0.25p,gray55,-",
             region=REGION_XY, projection=PROJ_XY)
```

四边标签不要依赖 `frame` 自动生成（斜边上的注记会错位/缺失）。做法：

1. 取一条经线/纬线与目标图框边的交点（案例 11 的 `edge_cross_x/y`）；
2. 用 `fig.text(x=..., y=..., text="170°E", justify="TC")` 画在框外；
3. 标签字号写进 `figure.font_sizes`，并做视觉检查（T2 不会判断框外手工标签
   与斜边的视觉贴合）。

## 4. 版面尺寸

- 斜 Mercator 的投影范围通常比经纬度矩形“更高/更扁”。先算
  `(X1-X0)/(Y1-Y0)`，再定 `frame_cm`；不要直接拿经纬度差当长宽比。
- 两个面板上下叠时，`layout.panels.gap_cm` 至少 0.8cm：上一面板的底部
  注记和下一面板的顶部标题容易撞。
- 竖直色标用绝对页面坐标（见 `pygmt-gotchas.md` §3.2），不要用
  `JMR+o` 猜色标厚度。
- 地图框外的经纬度标签、色标、标题都属于“页面级元素”；画之前先把原点
  归零，或把它们放在面板绘制之前。

## 5. 验收要点

- `map.frame_cm` 是矩形化后的图框尺寸；measure G2 能直接量。
- `acceptance` 里写清“中心/方位角/经纬网间隔”，让视觉检查有据可依。
- 经纬网线不要压过海岸线/数据主线：放在数据层之下，或改用更浅的
  `gray70`、虚线。
- 斜投影的四角是空白三角区；不要把标题/色标塞进角落，放在页面边距。