# 斜 Mercator（Hotine Oblique Mercator）版面

适用：需要把一张经纬度栅格旋转到某个方位角展示（例如夏威夷海山链、
转换断层走向、区域构造带），同时保留经纬网和四边注记。

## 0. 先走结构化渲染器（native `+r`，推荐）

plan 里写 `"projection": "Oa190/25.5/292/16c"`（或 `map.oblique: true`）后，
`render_figure.py` 默认走 **GMT 原生矩形框**：

1. 生成 `-Rwest/south/east/north+r`（例如 `160/20/220/30+r`）并直接交给
   `-JOa...`。`+r` 表示这四个数是矩形图框的**左下角和右上角**，GMT 会把
   经纬度网格铺满整个矩形框；
2. 如果 plan 的方位角不能让原生框高等于 `map.frame_cm[1]`，渲染器会在
   plan 方位角 ±10° 内搜一个最接近的方位角（plan 通常写“约 292°”）。
   生成的 `build/plot.py` 里会显示实际使用的方位角，通常只差 1–3°；
3. 网格不再重采样。四角落在名义经纬度框之外是**正常且正确的**：真实的
   ETOPO/重力网格比 20–30°N 大，矩形框的四角本来就会显示区域外数据，
   参考图 ex02 也是这样。不要为了“只显示 20–30°N”把角裁白；
4. 经纬网和注记由 GMT 自动完成（默认 `frame=["af", "WSne"]`，即左/下注记）。
   native 模式不需要 `oblique_graticule()`，也不要手写 `grat_*.txt` 或给
   坐标取负。

只有在原生框无法匹配 `map.frame_cm` 时才回退到重采样路径（§2B 会严格
裁到 `map.region`，四角是空白三角区）：渲染器在 ±10° 内找不到合适方位角
时自动回退，并在 stderr 打 WARN。**显式写 `"map.oblique_mode": "resample"`
不能覆盖这一点**：native 能匹配时仍走 native，显式值被忽略并打 WARN；
不要为了“裁掉四角区域外数据”去写它，那不是正确交付形态。

注意：
- native 模式支持 `grdimage`、`coast`、`plot`、`text`、`frame`；重采样兜底
  只支持 `grdimage`/`frame`/`raw`；
- `map.frame_cm` 仍要写目标矩形尺寸；native 会调方位角去匹配高度；
- native 图框由 GMT 保证**东在右、北在上**；不要手动给坐标取负。
- **共享标题直接写 `figure.title`/`figure.subtitle`**，渲染器会把它画在整组面板上方、
  计入自动页高，不需要 raw 图层或伪 `X` 投影。斜轴注记方向用
  `figure.gmt_config` 覆盖（渲染器对 `Oa` 已默认 `MAP_ANNOT_OBLIQUE="lon_horizontal"`
  和 `MAP_ANNOT_OFFSET_PRIMARY="0.22c"`，避免 160°E 与角上纬度注记相碰）：
  ```json
  "figure": {"title": "Hawaiian Topo and Geoid",
             "gmt_config": {"MAP_ANNOT_MIN_SPACING": "0"}}
  ```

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

- **`+r` 不是“投影坐标专用”，而是“左下/右上角矩形”。** 帮助原文：
  “Append +r if -R specifies the coordinates of the lower left and upper
  right corners of a rectangular area.” 地理坐标要按 **W/S/E/N** 顺序写：
  `-R160/20/220/30+r` 是左下角 (160,20)、右上角 (220,30)。
  写成常规 W/E/S/N 顺序的 `-R160/220/20/30+r` 会把 220 当南边界，报
  `South is outside -90 to +90 degree range`。投影坐标的 `-R` 则是
  `-R<xmin>/<xmax>/<ymin>/<ymax>`，不要和 `+r` 混为一谈。
- **小写 `Oa` 强制北半球极点，大写 `OA` 不强制。** 帮助原文：
  “Uppercase A|B|C removes enforcement of a northern hemisphere pole.”
  南半球或跨赤道的斜投影优先试大写。
- **`+v` 把斜赤道放到 y 轴**（默认 x 轴），只改朝向，不改变区域含义。

最小验证（只回答“这个投影/区域能否成立”，不生成交付图）：

```bash
gmt psbasemap -R160/20/220/30+r -JOa190/25.5/292/16c -Baf -P -Vd \
    >/dev/null 2>build/proto/oa_check.log
grep -E 'Map scale|ERROR' build/proto/oa_check.log
# 实测：Map scale is 327.18 km per cm，无 ERROR；输出是矩形图框。
# 对照：-R160/220/20/30（无 +r）是 2084.91 km/cm，比例尺/图框都不对。
```

## 2. 两种落版方式

### A. 原生 `-R...+r` 矩形框（默认）

```python
fig.grdimage(grid="topo.nc", cmap="geo", shading="+d",
             region="160/20/220/30+r",
             projection="Oa190/25.5/292/16c")
fig.basemap(region="160/20/220/30+r",
            projection="Oa190/25.5/292/16c",
            frame=["af", "WSne"])
fig.coast(shorelines="0.4p,black")   # 同样用这个 region/projection
```

- 图框是矩形，GMT 自己处理旋转和四边注记；`WSne` 只注记左/下。
- 网格比名义经纬度框大时，四角会显示区域外数据——这是斜轴矩形框的正常
  结果，参考图 ex02 即如此，不要当缺陷。
- 结构化渲染器默认走这条路；显式 `map.oblique_mode: "resample"` 不能强制 B
  （native 能匹配时会被忽略）。

### B. 重采样成 XY 矩形（兜底）

只有原生框无法匹配 `map.frame_cm` 时才用；不要为了“四角留白”选它（用户
确实要求严格裁切时走手写/模板路线）。做法：把
区域边界投到平面得到 `X0/X1/Y0/Y1`，在该矩形上建规则网格、反算经纬度、
用 `grdtrack` 采样原栅格，写 `xyz2grd`，再用 `-JX<宽>c/<高>c` 绘制。

代价是只采样 `map.region` 内的点，矩形框四角会变成 NaN/白色。渲染器的
`oblique_grid()` 已实现这条链路（含 `grdtrack -N` 保持行对齐、`OBLIQUE_FLIP`
修正 Oa 轴向），只在原生框无法匹配、渲染器自动回退时生成。

正/反变换公式（与 GMT `-JOa` 等价）：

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

## 3. 四边经纬网与注记

**native 模式**：直接依赖 GMT 的 `frame`（默认 `["af", "WSne"]`）。GMT 会按
`MAP_ANNOT_OBLIQUE` 在左/下边放经纬度标注；`map.graticule` 不参与 native
绘制。需要改间隔时写 `map.frame`，例如 `["xa10", "ya5", "WSne"]`。

**重采样兜底**：`-JX` 平面没有经纬度含义，渲染器会用 `oblique_graticule()`
按下边经度、左边纬度手动画网并标注。`map.graticule` 的 `lon/lat/pen/font/
labels` 只在这条路径生效。

手写兜底时不要让 `frame` 自动生成经纬网；按 `fwd()` 投影经纬线后用
`fig.plot` 画线、`fig.text` 标边。具体配方见旧版案例，但正常交付应优先
native，不需要这一步。

## 4. 版面尺寸

- 斜 Mercator 的投影范围通常比经纬度矩形“更高/更扁”。先算
  `(X1-X0)/(Y1-Y0)`，再定 `frame_cm`；不要直接拿经纬度差当长宽比。
- 两个面板上下叠时，`layout.panels.gap_cm` 至少 0.8cm：上一面板的底部
  注记和下一面板的顶部标题容易撞。
- 竖直色标用绝对页面坐标（见 `pygmt-gotchas.md` §3.2），不要用
  `JMR+o` 猜色标厚度。
- 地图框外的经纬度标签、色标、标题都属于“页面级元素”。共享标题写
  `figure.title`/`subtitle`（structured 路线由渲染器统一放页面顶部）；只有需要
  完全自由排版时才用 `raw`，并先把原点归零、把页面级元素放在面板之前。

## 5. 验收要点

- `map.frame_cm` 是矩形化后的图框尺寸；measure G2 能直接量。
- `acceptance` 里写清“中心/方位角/经纬网间隔”，让视觉检查有据可依。
- 经纬网线不要压过海岸线/数据主线：放在数据层之下，或改用更浅的
  `gray70`、虚线。
- native `+r` 的四角通常有数据（区域外）；只有 `oblique_mode: "resample"` 兜底才会出现空白三角区。不要把标题/色标塞进角落，放在页面边距。