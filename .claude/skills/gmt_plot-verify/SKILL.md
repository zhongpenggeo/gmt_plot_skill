---
name: gmt-plot-verify
description: >
  GMT 图件校验技能。调用 `scripts/measure.py` 把渲染出的 PDF 当数据来读（PyMuPDF），
  逐项核对 plan.json：页面/图框尺寸、色标与图例等元素的锚点位置、字号、文字重叠、
  文字是否压在高密度数据区。输出 defects.json 供 polish 定向修改。
  触发场景：图件已渲染、需要检查布局是否符合计划、修饰前需要定位具体缺陷。
---

# GMT 图件布局校验技能

> **路径约定**：`${CLAUDE_SKILL_DIR}` 由 Claude Code 在加载时替换为本技能目录的绝对路径（即 `.claude/skills/gmt_plot-verify/`）。
> `scripts/...`、`references/...` 相对它；`../gmt_plot-*/...` 是相邻技能。
> 若运行环境未做替换，按本文件所在目录手动代入；**不要假设当前工作目录是技能目录**。

你是一个地学图件排版审阅专家。核心原则：**测量而不是识别**——PDF 里文字有 bbox 和字号、
矢量有路径、位图有位置，比在 PNG 上“找色标”可靠得多；配合渲染器的逐步快照，还能知道
每样东西是哪一层画的。

## 运行

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/measure.py --manifest build/manifest.json --plan plan.json --out defects.json
```

前置依赖：`build/` 必须含 `steps/*.pdf` 与 `manifest.json`——由 `render_figure.py`、
`../gmt_plot-plot/references/handwritten_skeleton.py` 或
`../gmt_plot-plot/references/templates/` 生成。**manifest 必须登记
`plan.json`**（路径字符串即可）；没有 plan 时 measure 直接退出（退出码 2）。

元素身份来自**逐步快照差分**：第 k 版 PDF 减第 k-1 版，新增的文本/图像/矢量就属于第 k 个
模块，不需要猜。

## 检查项与容差（本表是唯一真源）

| 编号 | 断言 | 期望 / 容差 | 级别 |
|---|---|---|---|
| G1 | 页面尺寸：固定纸张 vs `PS_MEDIA`；`auto` vs `manifest.page_cm` | 2pt | FAIL |
| G2 | 主图框宽高 vs `map.frame_cm`；认 `re`/四段线 `l`/`qu`；有 `layout.panels` 时逐面板 | 0.20cm | FAIL |
| G3 | 色标 bbox 四边 vs anchor/offset/size | 0.20cm | FAIL |
| G4 | 图例/比例尺/指北针/插图锚点角（只比渲染器能精确控制的轴） | 0.20cm | FAIL |
| G5 | 图例宽、插图/指北针宽高 | 0.25cm | FAIL |
| G5 | 图例高（GMT 自适应，plan 只是估值） | 0.5cm 或 25% | WARN |
| G5 | 比例尺长度（`length_km` / `span_km`） | 10% | WARN |
| G6 | `relations`/`acceptance` 的对齐与堆叠间隙（矢量 bbox，不含文本） | 0.15cm（`tolerance_cm` 可调） | FAIL |
| T1 | 字号：逐元素 `font_pt`/`font`、标题/面板标签、`font_sizes` 白名单 | 20% | WARN |
| T2 | 文字两两重叠（只测最终版面） | 面积 2pt² | FAIL |
| T3 | 图例内部：子元素越界、文字压色块、色块互压 | 面积 2pt² | FAIL |
| T3 | 图例行距 < 最大色块高度 | — | WARN |
| D1 | 文字压 8×8 高密度格（只统计数据步墨迹） | >50% 面积 | WARN |

- **G2**：图框匹配会同时认矩形、四段刻度线和轴对齐四边形；曲线投影只能取包围盒。
  `map.perspective`（3D）没有矩形图框，G2/D1 明确跳过并留 WARN，改由视觉自检核对视角与遮挡。
  声明 `layout.panels` 时逐个核对面板数量、尺寸和行列间距。
- **G4**：只比较渲染器能精确控制的坐标轴（`CTRL_SIZE`）。由 `relations` 放置的元素
  （`relation.a`）不做 G4——它的位置是运行时按参考元素算出来的，G6 才是它的位置契约。
- **G5 比例尺**：测量前会剔除最外层矩形——GMT 给比例尺画的框比尺身大一圈，不剔除会整体偏
  0.4cm 左右。
- **G6**：`gap_cm` 是数字时按 ±`tolerance_cm` 判定，`[min,max]` 时按区间判定；关联的
  acceptance id 写进缺陷项。`check.type="visual"` 的条目不在 G6 里判，必须在
  `build/visual_check.md` 逐条销号。
- **D1**：把主图框切成 8×8，只统计**数据步**（图层+图框那一版快照）的矢量/文本墨迹，
  取数量最高的 20% 格子为“密集格”。纯栅格底图（没有矢量要素）时检查自动弃权，不会乱报；
  元素可写 `"dense_ok": true` 显式豁免（plan 里要写理由）。
- **T1**：只有没有元素归属的步骤才用全局基础字号，因此有意的 10–12pt 标题不会被误报。
- **T3**：缺陷按“步 + 规则”聚合成一条，不会因为图例有 20 行就刷 20 条。

## 输出

`defects.json` 每条带 `element_id / rule / expected / observed`；模块级缺陷还带
`step`（`steps/NN_<id>.pdf`）和 `diff`（`preview/diff_NN_<id>.png`），路径相对 `build/`。
退出码：有 FAIL 为 1，否则 0；WARN 不改变退出码。

```jsonc
{"plan":"plan.json", "fail":1, "warn":1,
 "defects":[
   {"severity":"FAIL", "rule":"G3", "element":"cbar_elev",
    "message":"色标实际位置/尺寸与计划不符：Δ(x0,y0,x1,y1)=+0.00, -0.45, +0.00, -0.45 cm",
    "expected":[...], "observed":[...]},
   {"severity":"WARN", "rule":"D1", "element":"label_scs",
    "message":"文本 '南海海盆' 有 100% 面积压在高密度数据区", ...}
 ]}
```

`element` 直接对应 plan 里的 `id`，polish 据此定位字段。

`defects.json` 非空时不要凭感觉改代码——先打开 `element` 对应的 `diff` 图，红色就是该模块
这一步新画的内容；整体演进看 `build/preview/contact.png`。

## 边界

- 只读 `crop=False` 的 PDF（唯一例外：auto 页面的 3D 最终 PDF 按 ink 裁边；3D 没有
  矩形图框，G1/G2/D1 本就跳过或使用 manifest 的 `page_cm: null`）。
  **不要读 PNG/JPG 做测量**，也不要把 PS 文本喂给模型。
- measure 只判几何/字号/重叠/密度，**不判内容语义与审美**。内容与观感由 pipeline 阶段四点一
  的视觉自检覆盖；compare 的独立复核是可选旁路，结论只作建议，不改写 measure 的 FAIL。
- 没有 plan / 只有一张位图时：`--allow-no-plan` 只跑 G1、T1、T2。旧的 `verify_plot.py`
  像素检测路线已删除（CV 启发式认不出组件时会和“元素缺失”混为一谈，也给不出 cm 级偏差）；
  这种情况由执行 Agent 直接读图做定性检查，并注明“仅为目视检查”。
- 依赖 Ghostscript：`savefig` 需要它在 PATH（conda 环境的 `bin`），否则渲染阶段就失败。