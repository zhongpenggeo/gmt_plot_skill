---
name: gmt_plot:verify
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

你是一个地学图件排版审阅专家。

## 首选：measure.py（对账 plan.json，不做图像识别）

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/measure.py --manifest build/manifest.json --plan plan.json --out defects.json
```

前置依赖：`build/` 必须含 `steps/*.pdf` 与 `manifest.json`——由 `render_figure.py`、
`references/handwritten_skeleton.py` 或 `references/templates/` 生成。**manifest 必须登记
`plan.json`**；没有 plan 时 measure 直接退出（退出码 2）。只有检查历史遗留产物才用
`--allow-no-plan`，那种模式只跑 G1 页面、T1 字号、T2 重叠。

- 元素身份来自**逐步快照差分**：第 k 版 PDF 减第 k-1 版，新增的文本/图像/矢量就属于第 k 个模块，不需要猜
- 检查项：
  - G1 页面尺寸：固定纸张 vs `PS_MEDIA`；`media="auto"` vs 渲染器写入 `manifest.json` 的 `page_cm`
  - G2 主图框实测尺寸 vs `map.frame_cm`。图框匹配同时认 `re`、四段线 `l` 和轴对齐四边形
    `qu`（GMT 的边框常是 `qu`），避免把图例/插图的白底误当主图框；声明了
    `layout.panels` 时逐个核对面板数量、尺寸和行列间距。`map.perspective`（3D）没有矩形
    图框，G2/D1 会明确跳过并留 WARN，改由视觉自检核对视角与遮挡
  - G3 色标 bbox vs anchor/offset/size（四个边的 Δ 以 cm 报告，容差 0.20 cm）
  - G4 图例/比例尺/指北针/插图的**锚点角**是否落在计划位置（容差 0.20 cm）；测的是渲染器唯一能精确控制的那一个点
  - G5 尺寸：图例宽度 FAIL、高度只 WARN（高度由 GMT 自适应，计划值只是估算）；插图/指北针宽高 FAIL；比例尺长度 WARN（依赖 `map.span_km` 的准确性）
  - D1 文本是否压在高密度数据区：把主图框切成 8×8，只统计**数据步**（图层+图框那一版快照）的矢量/文本墨迹，取数量最高的 20% 格子为"密集格"；某个文本有超过一半面积落在密集格上就 WARN。纯栅格底图（没有矢量要素）时格子数值都很低，检查自动闭嘴，不会乱报
  - G6 plan 的 `relations` / `acceptance`：把两个元素 step 的**矢量 bbox**（不含文本，避免页面标注平移污染）换算到图框 cm，量对齐偏差和堆叠间隙；`gap_cm` 是数字时按 ±`tolerance_cm`（默认 0.15）判定，`[min,max]` 时按区间判定。关联的 acceptance id 会写进缺陷项，便于逐条销号；`check.type="visual"` 的验收项不在 G6 里判，必须在 `build/visual_check.md` 逐条销号
  - T1 字号偏差、T2 文本两两重叠。T1 的允许字号逐元素推导：元素自己的 `font_pt` / `font`
  （如 `"10p"`）、标题/面板标签字号、以及 `figure.font_sizes` 白名单；只有没有元素归属的
  步骤才用全局基础字号。因此有意的 10–12pt 标题不会再被当成缺陷
  - T3 图例内部布局：只在本步新增的矢量里找图例框，检查子元素是否越界、文字是否压住色块/符号、色块之间是否重叠，以及行距是否小于色块高度。缺陷按"步 + 规则"聚合成一条，不会因为图例有 20 行就刷 20 条；阈值 2pt²，行距问题只 WARN
- 由 `relations` 放置的元素（`relation.a`）不再做 G4 锚点核对：它的位置是运行时按参考元素算出来的，G6 才是它的位置契约
- 比例尺的锚点测量会先剔除最外层矩形：GMT 给比例尺画的框比尺身大一圈，不剔除会整体偏 0.4 cm 左右
- 输出 `defects.json`：每条带 `element_id / rule / expected / observed`，模块级缺陷还带
  `step`（`steps/NN_<id>.pdf`）和 `diff`（`preview/diff_NN_<id>.png`），路径相对 `build/`
- 只读 `crop=False` 的 PDF。**不要读 PNG/JPG 做测量**，也不要把 PS 文本喂给模型
- 边界：measure 只判几何/字号/重叠/密度，**不判内容语义与审美**。这由 pipeline
  阶段四点一的视觉自检覆盖（执行 Agent 自己读 `build/out.png`）；
  `gmt_plot:compare` 的独立复核是可选旁路（默认关闭），结论是建议，不改写 measure 的 FAIL

`defects.json` 非空时不要凭感觉改代码——先打开 `element` 对应的 `diff` 图，红色就是该模块
这一步新画的内容；整体演进看 `build/preview/contact.png`。

## 兼容路径：verify_plot.py（无 plan.json 时的像素检测，已降级）

仅在没有 plan.json、或只有一张别人给的 PNG/JPG 时使用。它不是首选：组件检测靠 CV 启发式，
认不出来会和"元素缺失"混为一谈，且无法给出 cm 级偏差。它只查两件事：
1. 图例/色标/比例尺是否覆盖了主图框边框
2. 图例/色标/比例尺是否放置在数据高密度区域

## 设计理念

**测量而不是识别**。PNG 上的"找色标"永远有误检；PDF 里元素本来就是结构化的——
文字有 bbox 和字号，矢量有路径，位图有位置。配上渲染器的逐步快照，还能知道每样东西是哪一层画的。
因此本技能只把 PDF 当数据源，不再走图像识别路线。模型看图不再作为校验主路径：
只在用户要求时走可选的 `gmt_plot:compare` 独立复核（终审），且结论只作建议。

## 前提条件

1. 确认 PNG/JPG 图件文件已生成且可访问
2. `plan.md` 已由 `gmt_plot:plan` 生成（用于判断图中应有哪些组件）
3. 依赖安装：`pip install opencv-python-headless numpy Pillow`

## 检测逻辑

### 计划驱动

脚本解析 `plan.md`，**只检测计划中明确提到的元素**，避免将地图特征误判为组件：

| 场景 | 行为 |
|------|------|
| plan 提到色标 | 检测色标，未找到则报告 ❌ |
| plan 提到图例 | 检测图例，未找到则报告 ❌ |
| plan 提到比例尺 | 检测比例尺，未找到则报告 ❌ |
| plan **未**提到图例 | 跳过图例检测 |
| 未提供 plan | 检测所有元素（兼容模式） |

### 检测项一：边框覆盖检测

1. 检测主图框（内容边界扫描法，识别图框四条边）
2. 检测色标条（梯度分析法，搜索主图框外三个方向）
3. 检测图例（轮廓拟合法，搜索主图框内部带边框的浅色矩形）
4. 检测比例尺（水平梯度法，搜索图框底部交替黑白矩形模式）
5. 逐一检查每个已检测到的组件是否与主图框边框重叠（含 3px 边框/刻度容差）

报告内容：
- **❌ 不合格**：组件与图框边框重叠
- **✅ 通过**：组件与图框边框间有间距

### 检测项二：密度放置检测

1. 主图框内部划分为 8×8 网格
2. 每格计算颜色方差（60%）+ 边缘密度（40%）
3. 对每个已检测到的组件，计算其中心所在格的密度百分位
4. 密度 > 80 百分位 → ❌ 高密度区，可能遮挡重要数据
5. 密度 > 65 百分位 → ⚠️ 中等密度区，建议优化
6. 密度 ≤ 65 百分位 → ✅ 稀疏区，位置合适
7. 输出四角密度对比，推荐最佳放置角落

## 执行流程

### 第一步：运行 verify_plot.py

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/verify_plot.py <image_path> --plan plan.md [--output REPORT.md] [--output-dir DIR]
```

**参数说明：**
| 参数 | 默认值 | 说明 |
|------|--------|------|
| `image` | （必填） | 待校验的 GMT 图件路径（png/jpg） |
| `--plan plan.md` | 建议提供 | 绘图计划文件，用于确定预期元素 |
| `--output REPORT.md` | `verify_report.md` | 校验报告输出路径 |
| `--output-dir DIR` | `.` | 输出目录 |

**示例：**
```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/verify_plot.py ./output.png --plan plan.md --output verify_report.md
```

### 第二步：解读校验报告

脚本执行成功后，读取校验报告，重点关注：

- **检查一（边框覆盖）**：如有 ❌，说明组件贴住了图框，需要在 GMT 中调整偏移参数
- **检查二（密度放置）**：如有 ❌/⚠️，说明组件可能遮挡了重要数据，需要移到数据稀疏的角落
- **四角密度对比**：报告会给出四个角的密度值和建议最佳位置

然后将校验结果告知用户，供 `gmt_plot:polish` 阶段修改。

## 校验报告格式

```markdown
## 图件布局校验报告

### 基本信息
- 校验图件: <路径>
- 图件尺寸: WxH px
- 校验时间: <时间戳>

### 元素检测结果
| 元素 | 计划预期 | 检测结果 |
|------|----------|----------|
| 色标 | ✅/—     | ✅/❌     |
| 图例 | ✅/—     | ✅/❌     |
| 比例尺 | ✅/—   | ✅/❌     |

### 检查一：组件是否覆盖主图框边框
✅ 通过  /  ❌ <问题描述> + 修改建议

### 检查二：组件是否放置在数据高密度区域
✅ 通过  /  ⚠️❌ <问题描述> + 修改建议

### 主图框信息密度分布（8×8 网格）
<ASCII 密度热力图>
四角密度 + 建议最佳放置位置
```

## 错误处理

如果脚本执行失败：
1. 确认 `pip install opencv-python-headless numpy Pillow` 已安装
2. 检查图件是否存在且可读（支持 PNG/JPG）
3. 如果主图框检测不到（无边框图件），脚本会使用保守的 fallback 边界
4. 如果某组件未检测到，该组件对应的检查会被跳过

## 使用限制

1. 仅适用于 GMT 标准单幅主图布局
2. 多子图场景检测可能不完整
3. 建议图件分辨率不低于 300×300 像素
4. 图件应有可见的边框线，否则主图框检测精度下降
5. 不检测指北针、标题、经纬度标注等其他元素
