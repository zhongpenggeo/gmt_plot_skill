# 高级版式模板

结构化渲染器（`render_figure.py`）覆盖二维地图/剖面/图例/色标等常用组合。
以下能力不在渲染器里，但也不能因此绕过契约：复制模板到 `build/`，改顶部
CONFIG，照常要求 plan、preflight、steps、manifest、measure、finalize。

模板脚本是**独立交付物**：运行时**不读** `plan.json`。CONFIG 里的页面、图框、
视角、面板行列/间距必须与 plan 对齐；plan 只供 preflight/measure/finalize 使用。
`finalize.py --rerun` 会在删掉 plan 链的临时副本里重跑模板来验证这一点。

| 需求 | 模板 | 关键 plan 字段 |
|---|---|---|
| 三维地形/曲面/贴图 | `template_3d_surface.py` | `render_mode: "template"`, `map.perspective` |
| 三维柱/杆 | `template_3d_bars.py` | 同上 |
| 多面板组合图 | `template_panels.py` | `layout.panels`, `map.frame_cm`（单面板） |
| 图案/纹理填充 | `template_patterns.py` | `render_mode: "template"`, `map.frame_cm` |

## 最小 plan（模板路线）

```json
{
  "case": "3d_relief",
  "render_mode": "template",
  "figure": {"page_cm": [16.0, 10.5], "base_font_pt": 8},
  "map": {"perspective": [200, 30]},
  "layout": {"panels": {"rows": 1, "cols": 1, "gap_cm": 0}},
  "acceptance": [
    {"id": "A1", "text": "东南视角，主体曲面占比 > 50%",
     "check": {"type": "visual"}}
  ]
}
```

`check.type="visual"` 表示几何测量判不了、必须在 `build/visual_check.md` 里逐条销号的
验收项（视角、遮挡、纹理可辨性等）；`relation` / `containment` 仍由 measure G6 自动核对。

二维模板把 `map.perspective` 换成 `map.frame_cm: [w_cm, h_cm]`。多面板图
用 `layout.panels` 声明行列和间距，`map.frame_cm` 写**单个面板**尺寸。

## 版面参数建议

- **页面**：`figure.page_cm` 要容得下“图框 + 2×页边距”。3D 透视 + 竖直色标通常
  需要 16×10.5cm；9×7cm 的二维图需要 13×10cm。measure 会检查图框是否越出页面。
- **面板间距**：`gap_cm` 是图框之间的净间距。列间距 ≥0.5cm（相邻角的刻度注记
  不会撞在一起），行间距 ≥0.8cm（上一行的底部注记与下一行标题之间留空）。
  间距不够时 measure 的 T2 会报文字重叠，或视觉自检能直接看出来。
- **3D 自动居中**：3D 模板先画一张草稿、量出内容包围盒，再整体居中重画。内容超出
  可用区域时会在 stderr 给出尺寸警告；先加大页面，或缩小 `PROJECTION`/`ZSIZE`。
  3D 轴注记由 GMT 按 70% 绘制，measure 的 T1 已接受这一比例。
- **面板模板不用 `fig.subplot`**：GMT 会在 margins 之外自动加刻度注记空间，实际
  间距无法与 plan 对齐。模板按 `MARGIN + col*(SUB_W+gap)` 逐面板定位，间距即
  `gap_cm`，且每个面板单独一张快照便于归因。

## 三条硬约束

1. 流程要求 `plan.json`，但模板**不读**它；CONFIG 必须与 plan 一致，删掉 plan 后
   脚本仍要能独立重跑（`finalize.py --rerun` 会验证）。
2. 每个逻辑层后调用 `snap()`；`build/steps/` 是 measure 做逐层归因的依据。
3. 最终 `savefig(..., crop=False)` 并把 `manifest.json` 写到 `build/`（`plan` 字段
   只写路径字符串，不读取）。

## 模板改完后的标准收尾

```bash
python3 .../gmt_plot-plan/scripts/preflight.py plan.json
python build/gmt_plot_hand.py
python3 .../gmt_plot-verify/scripts/measure.py --manifest build/manifest.json
# 视觉检查写入 build/visual_check.md
python3 .../gmt_plot-pipeline/scripts/finalize.py --workdir . --rerun
```