# 高级版式模板

> **斜轴墨卡托（`Oa`）或多面板先别抄模板。** 结构化渲染器已支持
> `map.oblique` / `projection` 含 `Oa`：默认发 `-Rwest/south/east/north+r`
> + `Oa`，GMT 自己把网格铺满矩形框。只有原生框匹配不了 `frame_cm` 时才回退
> 到重采样。先跑
> `python3 .claude/skills/gmt_plot-plot/scripts/render_figure.py plan.json`，
> 细节见 `../oblique-mercator.md`。

结构化渲染器（`render_figure.py`）覆盖二维地图/剖面/图例/色标，以及
`subplot` 多面板和 `grdview`/`plot3d` 三维。下面这些是渲染器仍不覆盖、
或需要比结构化字段更精细控制的版式；复制模板到 `build/plot.py` 或
`build/proto/`，改顶部 CONFIG，照常要求 plan、preflight、steps、manifest、
measure、finalize。

选模板前先跑
`python3 .claude/skills/gmt_plot-plan/scripts/route.py --list` 与
`route.py --show <pattern>`；把返回的 pattern/reference 写进 plan。模板路线要在
`route.fallbacks` 里登记 `kind: template`、缺失能力、参考文件和需要视觉销号的 id。

统一收尾是
`python3 .claude/skills/gmt_plot-pipeline/scripts/finalize.py --workdir . --ensure --rerun`；
不要只跑模板脚本或只写 `visual_check.md` 就结束。

模板脚本是**独立交付物**：运行时**不读** `plan.json`（不变量见
`../../../gmt_plot-pipeline/SKILL.md`「重要原则」7）。CONFIG 里的页面、图框、
视角、面板行列/间距必须与 plan 对齐；plan 只供 preflight/measure/finalize 使用。
`finalize.py --rerun` 会在删掉 plan 链的临时副本里重跑模板来验证。

| 需求 | 模板 | 关键 plan 字段 |
|---|---|---|
| 三维地形/曲面/贴图 | `template_3d_surface.py` | `render_mode: "template"`, `map.perspective` |
| 三维柱/杆 | `template_3d_bars.py` | 同上 |
| 多面板地图/组合图（每格内容不同、共享色标、面板标签） | `template_panels.py` | `layout.panels`, `map.frame_cm`（单面板） |
| XY 多面板（折线/散点/误差棒/置信带、对数轴、共享轴标题） | `template_xy_panels.py` | `layout.panels`, `map.frame_cm` |
| 栅格掩膜/陆地裁剪 + 顶部色标 + 说明框 | `template_clipped_image.py` | `map.region`, `map.frame_cm`, `elements.colorbar` |
| 图案/纹理填充 | `template_patterns.py` | `render_mode: "template"`, `map.frame_cm` |

## 最小 plan（模板路线）

```json
{
  "case": "3d_relief",
  "render_mode": "template",
  "route": {
    "pattern": "3d_surface",
    "reference": "gmt_plot-plot/references/templates/template_3d_surface.py",
    "fallbacks": [{
      "kind": "template", "target": "figure",
      "reason": "模板控制遮挡与贴面", "missing_capability": "精细 3D 遮挡",
      "reference": "gmt_plot-plot/references/templates/README.md",
      "requires_visual": ["A1"]
    }]
  },
  "figure": {"page_cm": [16.0, 10.5], "base_font_pt": 8},
  "map": {"perspective": [200, 30]},
  "layout": {"panels": {"rows": 1, "cols": 1, "gap_cm": 0}},
  "acceptance": [
    {"id": "A1", "text": "东南视角，主体曲面占比 > 50%",
     "check": {"type": "visual"}}
  ]
}
```

`check.type="visual"` 表示几何测量判不了、必须在 `build/visual_check.json` 里逐条销号的
验收项（视角、遮挡、纹理可辨性等），每项要带 `status: PASS`、具体 `evidence`、
实际打开过的 `reviewed_artifacts` 和当前 PDF 的 `pdf_sha256`；
`build/visual_check.md` 只作摘要。
`relation` / `containment` 仍由 measure G6 自动核对。

二维模板把 `map.perspective` 换成 `map.frame_cm: [w_cm, h_cm]`。多面板图
用 `layout.panels` 声明行列和间距，`map.frame_cm` 写**单个面板**尺寸。

## 面板元素与共享色标

`template_panels.py` 的 `PANELS` 每项除了 `region/title`，还可以：

- `grid`/`cmap`/`coast`：默认 `draw_panel_content()` 消费；
- `label`：右上角白底黑框标签（Original / Equalized 之类）；
- 需要每格完全不同的内容时，直接改 `draw_panel_content(n, spec, common)`
  的分支，不要在调用方手算面板坐标。

跨面板共享色标放在 `SHARED_COLORBARS`，使用**页面绝对坐标**，在面板之前画：

```python
SHARED_COLORBARS = [{
    "cmap": "geo", "x": PAGE_W/2, "y": 1.0, "length": 12.0,
    "width": 0.4, "horizontal": True, "anchor": "BC",
    "frame": ["a500", "+lElevation (m)"], "nan": True,
}]
```

plan 里对应写成 `elements`：

```json
{"id": "cbar", "type": "colorbar", "anchor": "TC",
 "size_cm": [12.0, 0.4], "offset_cm": [0.0, 1.0], "shared": true}
```

`shared: true` 表示色标按**整幅版面**的宽/高计算锚点，而不是单个面板；
measure 的 G3 会用 `layout.panels` 的总宽高核对。注意 `anchor` 是色标的哪个角
对齐参考点：`TC` + `offset_cm=[0,1.0]` 表示色标**上边缘**在总版面上边之上
1.0cm（色标厚度 0.4cm 时净距 0.6cm）；若写 `BC`，offset 是离**下边缘**的距离，
放在网格上方要写成 `总版面高 + 净距`。多面板图里若色标只属于
某一个面板，必须写 `"panel": N`（1-based），否则 measure 会按最近面板
解释并给 WARN。

面板标签（"(a)" 这类）在模板里由 `PANELS[i]["label"]` 画；结构化单幅图可以在 plan 里写
`{"id": "tag_a", "type": "panel_label", "text": "(a)", "anchor": "TL",
"offset_cm": [0.3, -0.3]}`，渲染器生成的 `fig.text(position="TL", offset=("0.3c","-0.3c"),
fill="white", pen="0.6p,black", clearance=...)` 与模板同款白底黑框，字号取
`figure.panel_label_pt`。

## 版面参数建议

- **页面**：`figure.page_cm` 要容得下“图框/面板网格 + 2×页边距”，并给
  页面标题、图例、色标留出空间。2×2 的 5×3.6cm 面板建议 14×12cm；
  单幅 10×7cm 地图建议 15×11cm。measure 会检查图框是否越出页面。
- **面板间距**：`gap_cm` 是图框之间的净间距。列间距 ≥0.5cm，行间距 ≥0.8cm。
  间距不够时 measure 的 T2 会报文字重叠，或视觉自检能直接看出来。
- **3D 自动居中**：3D 模板先画一张草稿、量出内容包围盒，再整体居中重画。
  内容超出可用区域时会在 stderr 给出尺寸警告；先加大页面，或缩小
  `PROJECTION`/`ZSIZE`。3D 轴注记由 GMT 按 70% 绘制，measure 的 T1 已接受。
  结构化 `grdview`/`plot3d` 也能直接渲染；需要**精确居中/固定纸张**时仍用模板。
- **3D 栅格规模**：`grdview` 会为每个网格节点生成面片；高分辨率地形叠加高分辨率
  drape（例如 1000×667 的贴图）可能让一次 `savefig` 超过 2 分钟。模板默认
  `RESAMPLE_MAX_CELLS=120000`，会分别对 `GRID` 和 `DRAPE` 用 `gmt grdsample`
  降到可控规模；需要更多细节时逐步调大，先用 120k 跑通整条交付链。若渲染仍慢，
  先把 `DRAPE` 降到与 `GRID` 同量级，再考虑 `SURFTYPE="i"`。
- **面板模板不用 `fig.subplot`**：GMT 会在 margins 之外自动加刻度注记空间，
  实际间距无法与 plan 对齐。模板按 `MARGIN + col*(SUB_W+gap)` 逐面板定位，
  间距即 `gap_cm`，所有面板完成后只存一个 `layout` 帧检查点。结构化多面板已支持：
  plan 里用 `"type":"subplot"` + `layout.panels`，不需要模板。
- **页面原点**：所有模板开头都有 `fig.shift_origin("0c","0c")`，抵消 PyGMT
  默认的 1 英寸内缩；随后 `os.chdir(ROOT)`，DATA 等路径写相对于工作区根的短路径。
  `ROOT` 判定同时支持 `build/plot.py`、`build/proto/*.py` 和其他目录，复制回交付名时不要手改层级。
  原因和手写注意点见 `../pygmt-gotchas.md` §1。

## 三条硬约束

1. 流程要求 `plan.json`，但模板**不读**它（不变量见 pipeline「重要原则」7）；
   CONFIG 必须与 plan 一致。
2. 只在最终数据/图框和一目了然的测量元素后调用 `snap()`；不要为每层、每个面板或普通文字
   导出全图。`build/steps/` 是 measure 做元素归因的依据，不是视觉审阅材料。
3. 最终 `savefig(..., crop=False)`，并把 `manifest.json` 写到 `build/`。

## 模板改完后的标准收尾

```bash
python3 .../gmt_plot-plan/scripts/preflight.py plan.json
python build/plot.py
python3 .../gmt_plot-verify/scripts/measure.py --manifest build/manifest.json
# 视觉检查写入 build/visual_check.json（md 仅摘要）
python3 .../gmt_plot-pipeline/scripts/finalize.py --workdir . --ensure --rerun
```

版面/色标/文字的实测坑位见 `../pygmt-gotchas.md`；斜 Mercator 见
`../oblique-mercator.md`；描边地名见 `../outlined-labels.md`。

## 投影示例

投影选择规则（范围/纬度 → 投影族，含已实测的 `projection` 字符串）见
`../../../gmt_plot-plan/references/projection-guide.md`。需要官方可运行示例时，
按投影族查 PyGMT 的 32 个投影页 <https://www.pygmt.org/latest/projections/>：

| 投影族 | PyGMT 示例 | 本项目写法（plan 的 `map.projection`） |
|---|---|---|
| 全球折中 | Robinson / Winkel Tripel / Mollweide | `N12c` / `R180/12c` / `W12c` |
| 等面积圆锥 | Albers | `B105/25/25/47/12c` |
| 等角圆锥 | Lambert Conformal | `L105/25/20/50/12c` |
| 方位 | Orthographic / Stereographic | `G105/25/12c` / `S0/90/12c` |
| 横轴 / UTM | Transverse Mercator / UTM | `T137/12c` / `U54/12c` |
| 斜轴 | Oblique Mercator | `Oa65/15/45/12c` |

这些字符串都在 GMT 6.7.0 + PyGMT 0.19 上渲染过；复制到模板时同时改
`REGION` 与 `FRAME_W/H`，measure 会按图框尺寸核对。
