# PyGMT/GMT 6.7 实战坑位

只记录在 6.5–6.7 + PyGMT 0.19 上实测过、会直接影响版面/验收的行为。
模板和手写脚本共用这些做法；遇到“图元凭空消失/偏移 1 英寸/字号变小”先查这里。

## 1. 页面原点与 `shift_origin`

- PyGMT `Figure()` 的**第一个绘图对象**默认从页面内缩约 1 英寸开始。
  在画任何东西之前先归零：

  ```python
  fig = pygmt.Figure()
  fig.shift_origin(xshift="0c", yshift="0c")   # first call: reset to page corner
  ```

- `shift_origin` 之后的调用是**相对当前原点**的位移，不是绝对定位。
  逐面板排版时自己累计 `cur_x/cur_y`；画完面板要放页面级元素（图例、色标）时，
  用 `shift_origin(-cur_x, -cur_y)` 回到页面左下。
- 页面标题、共享轴标题、页面图例如果放在面板之后，必须先回到页面原点；
  否则它们会以最后一个面板原点为基准，跑到页面外或压在数据上。
- 面板位置不要用 `fig.subplot`：GMT 会在 `margins` 之外再加刻度注记空间，
  实际图框间距无法与 plan 的 `layout.panels.gap_cm` 对上。用
  `MARGIN + col*(SUB_W+gap)` 逐面板 `shift_origin`。

## 2. 页面坐标文字

```python
fig.text(x=PAGE_W/2, y=PAGE_H-0.55, text="Title",
         region=[0, PAGE_W, 0, PAGE_H],
         projection=f"X{PAGE_W:g}c/{PAGE_H:g}c",
         justify="CT", no_clip=True)
```

- 必须同时给 `region` 和 `projection`；只给 `x/y` 会报
  `text [ERROR]: Must specify -R option`，或者继承最后一个面板的投影。
- 前提是原点已经归零。先画面板、再直接这样写标题，坐标会相对最后一个面板。
- 多行说明框用**字面量** `\n`（Python 写成 `"line1\\nline2"`）：
  GMT 会把真实换行截断，只画第一行。模板里统一
  `NOTE.replace("\n", "\\n")`。

## 3. 色标

### 3.1 GMT ≥ 6.5 自动缩小色标字号

GMT 6.5 起，色标文字大小会按 `sqrt(colorbar_width / 15cm)` 缩放：

| 色标宽 | 设定 | 实际 |
|---|---|---|
| 6.2 cm | 7 pt | ≈4.5 pt |
| 11 cm | 8 pt | ≈6.84 pt |
| 12 cm | 8 pt | 8.0 pt（`-H` 现代色标） |

对策：给 `colorbar` 传 `H=True`（PyGMT 0.19 通过 `**kwargs` 转成 `-H`，
现代色标不缩放），或者按比例把 `FONT_ANNOT_PRIMARY` 预补偿。measure 的 T1
在色标字号不符时会带这条提示。

### 3.2 位置：`JMR+o` 与计划 bbox 不是一回事

手写脚本常用：

```python
fig.colorbar(cmap="geo", position="JMR+o0.9c/0c+w6.2c/0.38c")
```

`JMR` 把色标**右边缘**放在图框右侧外 0.9cm，色标向左长 6.2cm；而 plan 的
`anchor=MR, offset_cm=[0.9,0]` 表示“锚点在图框右中 + 0.9cm，尺寸为
`size_cm=[L,T]`”，bbox 左边缘是 `frame_right + 0.9 - L`。两者会差一个色标
厚度；measure G3 会如实报 x 偏移。

按计划 bbox 精确放置：

```python
# plan: anchor="MR", offset_cm=[0.9, 0], size_cm=[6.2, 0.38]
x0 = FRAME_W + 0.9 - 6.2        # left edge, cm from frame left
y0 = FRAME_H / 2 - 0.38 / 2     # bottom edge, cm from frame bottom
fig.colorbar(cmap="geo",
             position=f"x{x0:g}c/{y0:g}c+jBL+w6.2c/0.38c",
             H=True)
```

`x.../y...` 是**页面坐标**（当前原点起算），`+jBL` 表示参考点是色标左下角。
先 `shift_origin` 回页面原点，再把图框偏移（`MARGIN`）加进 `x0/y0`。

### 3.3 顶部横向色标

```python
fig.colorbar(cmap="geo",
             position=Position((MARGIN + FRAME_W/2, MARGIN + FRAME_H + 0.75),
                               cstype="plotcoords", anchor="BC"),
             length="8c", width="0.35c", orientation="horizontal",
             frame=["a1000", "+lElevation (m)"], nan=True, H=True)
```

`cstype="plotcoords"` 的坐标从**当前原点**起算、y 向上；面板画完后先
`shift_origin` 回页面原点，否则 `x/y` 会叠加最后一个面板的位移。

## 4. 图例（legend spec）

PyGMT 0.19 的 `legend(spec=...)` 只接受 GMT 文本规范，不接受 dict 列表。
`S` 行格式：

```text
S <dx1> <symbol> <size> <fill> <pen> <dx2> <label>
```

实测可用的写法：

```python
spec = "\n".join([
    # 线：size 是线段长度，fill 用 - 占位
    "S 0.25c - 0.5c - 0.9p,steelblue 0.5c Observed",
    # 矩形色块
    "S 0.2c r 0.35c/0.2c gray80 0.3p,black 0.5c 95% CI",
    # 圆点
    "S 0.2c c 0.16c red 0.3p,black 0.5c Count",
])
fig.legend(spec=io.StringIO(spec + "\n"), position=..., box="+gwhite+p0.5p,gray40")
```

- 线图例漏掉 `size`/`fill` 字段会把 pen 当 size，产生
  `Length <unit> k not supported`、`Pen name Observed not recognized` 之类警告。
- spec 里不要用 `#1f77b4`：`#` 会被当注释/截断。用 `steelblue` 或 `31/119/180`。
- 图例默认 `FONT_ANNOT_PRIMARY`；字号要写进 `figure.font_sizes`，否则 T1 会报。
- 图例和面板/轴注记重叠时 T2 会报文字重叠；把图例放到面板网格上方的页边距，
  或缩小到不与任何注记相交的位置，不要靠透明底硬压。

## 5. 栅格掩膜/裁剪

PyGMT 没有 `Figure.clip`。要“只保留陆地区域”，不要走 PS 剪切状态，直接改栅格：

```python
pygmt.grdlandmask(region=REGION, spacing=spacing, mask_values=[1, 0],
                  resolution="high", outgrid="mask.nc")
subprocess.run(["gmt", "grdmath", "topo.nc", "mask.nc", "MUL",
                "=", "topo_masked.nc"], check=True)
fig.grdimage(grid="topo_masked.nc", cmap="geo", region=REGION,
             projection=PROJECTION, shading=True)
```

- 掩膜必须和主栅格**同尺寸/同配准**，否则 `grdmath` 报
  `grid files not of same size!`。用 `gmt grdinfo -C topo.nc` 的第 8/9 个字段
  （xinc/yinc）生成掩膜，模板的 `grid_spacing()` 已处理。
- 多边形掩膜用 `pygmt.grdmask(data=poly, inside=1, outside="NaN")`。
- 掩膜后色标、标题、说明框都画在掩膜之外，不受 NaN 影响。
- 栅格画完后再画一次 `basemap`，避免图像盖住边框/刻度。

## 5.1 斜轴墨卡托 `Oa` 的页面尺寸

关键是 `-R` 要带 **`+r`**，并按 **W/S/E/N** 顺序写左下/右上角：

```python
# ✅ 16 x 9.x cm 的矩形框，网格铺满
region = "160/20/220/30+r"
projection = "Oa190/25.5/292/16c"
fig.grdimage(grid="HI_topo_02.nc", region=region, projection=projection)
```

- `-R160/220/20/30`（无 `+r`）会让 GMT 按地理 W/E/S/N 重算旋转图框，实测
  map scale 2084.91 km/cm 且页面/比例尺不对；
- `-R160/220/20/30+r` 把 220 当南边界，报
  `South is outside -90 to +90 degree range`；
- `-R160/20/220/30+r` 才是左下 (160,20)、右上 (220,30)，map scale
  327–335 km/cm，图框是标准矩形，measure G2 能量。

图框高度由区域 + 方位角决定。渲染器会在 plan 方位角 ±10° 内微调，使
`map.frame_cm[1]` 匹配；生成的脚本里能看到实际方位角（通常与 plan 差 1–3°）。

只有原生框无法匹配尺寸时才自动回退到重采样：
`mapproject -I -R<地理框>` + `grdtrack -N` + `xyz2grd` + `-JX`。这条路径只
采样 `map.region` 内的点，四角会是 NaN/白色；正常交付不要走它。显式写
`map.oblique_mode: "resample"` 不能强制裁白：native 能匹配时会被忽略。

不要再用 `gmt psbasemap` 盲试图框；同一个选项失败两次就查
`oblique-mercator.md` §1.1 或 `gmt psbasemap -?` 的 `-R` 段。

## 6. 图案、透明与字体

- 图案填充：`p8p`（内置 8 号）、`p24+r300`（栅格图案 24，300dpi）。
  低 dpi 在大图里会糊；图例色块用 `S ... r ... <pattern> ...`。
- `pen="none"` 不是合法画笔；不画轮廓用 `pen=False`。`pen="0.4p,black"`
  才是零宽度以上的实线。
- 上下标（`Coherency²`、`z_n`）在 PDF 里是 ~70% 字号的独立 span。measure
  T1 已按“同一行、字号 <80%、基线偏移 >15%”识别为 script 并跳过；
  不要把这种 span 当正文小字去报缺陷。
- `savefig` 需要 Ghostscript 在 PATH 上（conda 环境的 `bin`）；否则报
  `psconvert [ERROR]: Cannot execute Ghostscript (gs)`。

## 6.1 输入路径过长（GMT C 层崩溃）

实测：`fig.grdimage(grid="<130 字符绝对路径>", shading="+d")` 触发
`*** stack smashing detected ***`，进程直接 abort；同一条路径去掉 `shading`
能跑，120 字符的路径加 `shading` 也能跑。这是 GMT 6.7 C 层的固定缓冲区问题，
不是 PyGMT 参数错误，也不是脚本逻辑错误。

规避：生成脚本开头 `os.chdir(BASE)`（plan 所在目录），数据路径写**相对路径**；
`BASE` 由脚本自身位置推导（`__file__.parent / '..'`），工作区整体复制/移动后仍可用。
手写脚本和模板同样遵守这条。不要把“绝对路径更保险”带进 GMT 输入参数。

## 7. 交付前 30 秒检查

1. 页面标题/图例/色标是否在页内，且没有压住轴注记（T2）？
2. 色标实际字号是否被 GMT 6.5+ 缩放（T1）？
3. 面板图框尺寸、行列间距是否等于 plan（G2）？
4. 是否有最终数据/图框检查点和必要的元素 `snap()`，且没有逐行/逐文字重复导出？
   manifest 的 `plan` 是否只写路径？
5. 删掉 `plan.json` 后脚本是否还能重跑（`finalize.py --rerun`）？
