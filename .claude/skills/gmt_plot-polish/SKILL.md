---
name: gmt-plot-polish
description: >
  GMT 绘图流水线的修饰阶段。根据 defects.json、视觉证据和用户意见修改 plan/模板 CONFIG，
  重渲染并重测，直到 FAIL 清零或用户接受。通常在 gmt-plot-pipeline 内运行；只有用户明确
  要求“只修这一版/按这份反馈润色”时才单独使用。
---

# GMT 图件修饰技能

> **路径约定**：`${CLAUDE_SKILL_DIR}` 由 Claude Code 在加载时替换为本技能目录的绝对路径（即 `.claude/skills/gmt_plot-polish/`）。
> `scripts/...`、`references/...` 相对它；`../gmt_plot-*/...` 是相邻技能。
> 若运行环境未做替换，按本文件所在目录手动代入；**不要假设当前工作目录是技能目录**。

你的任务是接收反馈，**改 plan.json → 重渲染 → 重测量**，产出改进后的图件。
主链路是 PyGMT（`render_figure.py`），所以绝大多数修改只是改 json 里的数值，
不需要动代码。

改数值之前先定位到元素：`defects.json` 里元素级条目的 `step` / `diff` 指向
`build/steps/NN_<id>.pdf` 和 `build/preview/diff_NN_<id>.png`（相对 `build/`）。
打开差分图，红色就是该元素这一步画上去的内容；整体版式看
`build/preview/lowres/final.png`。**不要靠对比多张累计 PDF 猜是哪一层。**

## 核心特性：独立运行

反馈来源：

1. **`defects.json`**：`gmt_plot-verify` 产出的几何缺陷，带 check id（G2/G3/G4…）与模块归属
2. **用户直接建议**：对话中提出的修改意见
3. **用户建议文件**：如 `review_user.md`，逐条处理
4. **视觉自检**：`build/visual_check.json` 中每项的
   `status/evidence/reviewed_artifacts/artifact`
   （pipeline 阶段四点一，执行 Agent 自己看图后的结构化销号），
   `build/visual_check.md` 只作人读摘要。这是主流程的常规反馈来源，不需要额外模型调用。
5. **可选独立复核**：`build/review/review_findings.json`（`gmt_plot-compare` 归一化后的模型意见）
   及其可读版 `review_model.md`。先按 `severity` 排队：fail > warn > info；
   `plan_path` 有值就落到该字段，没有就按 `dimension` 找位置。
   **模型意见是建议**：与用户需求冲突时以用户为准；改完仍要 preflight → render → measure。

## 前提条件

1. `plan.json` 存在（当前版本）
2. `build/manifest.json` + `build/out.pdf` 存在（上一轮渲染产物）
3. 有至少一种反馈来源

## 反馈 → plan.json 字段映射

| 反馈/缺陷 | 改哪里 |
|-----------|--------|
| 色标位置偏了（G3） | `elements[<id>].anchor` / `offset_cm` |
| 色标太短/太粗 | `elements[<id>].size_cm` = [厚, 长] |
| 色标注记压到图上（T2/D1） | 换 anchor 到外侧，或由渲染器自动 `+mal` 翻面后仍不够就挪位置 |
| 色标数值范围不对 | `elements[<id>].cpt` → `{"base": ..., "range": [min,max,step]}` |
| 图例/比例尺/指北针位置偏（G4） | `anchor` / `offset_cm`（注意 offset 是锚点角相对图框角，放框外要减元素尺寸） |
| 图例/比例尺尺寸不对（G5） | `size_cm`、`items`、`length_km` |
| 字号不对（T1） | `figure.base_font_pt` 与各 `font_pt` 字段 |
| 文字压数据（D1） | 挪 `elements[].anchor/offset_cm`，或加 `dense_ok: true` 并说明理由 |
| 文字互相重叠（T2） | 缩小字号、挪位置、删冗余标注 |
| 图框尺寸不对（G2） | `map.frame_cm` / `projection` |
| 换色标 | `layers[].cmap` 或 `elements[].cpt.base` |
| 换数据/分辨率 | `layers[].data` |
| 加/删元素 | `elements` 数组增删（anchor/offset_cm/size_cm 必填） |
| 加海岸线/国界 | `layers` 里 `coast` 分支的参数 |
| 独立复核 content/data：范围/数据/分类错误 | 先核对数据与 `categorical` 审计；再改 `layers[].data/cpt` |
| 独立复核 annotation：标注缺失/含义不清 | 补 `elements[].text`、图例项、色标 `label` |
| 独立复核 layout：可读性/拥挤/抢戏 | `anchor/offset_cm/size_cm`，或加 `relations` 声明相对位置 |
| 独立复核 requirement：缺用户要求的元素 | 在 `elements/layers` 补元素，必要时加 `acceptance` |
| 独立复核 technical：模糊/分辨率/裁切 | `figure.dpi`、`media`、`frame_cm`，或改输出格式 |

**优先改 json，不改渲染器。** 单个图层/参数表达不了的需求，先用 plan 的 `raw` 图层
（原样输出、不参与几何测量）；整张图表达不了时用
`../gmt_plot-plot/references/handwritten_skeleton.py` 手写。手写脚本把几何值写进自己的
CONFIG，运行时不要读 plan.json（plan 仍是测量契约，`finalize.py --rerun` 会删掉它重跑）。
只有**反复出现**的需求才回主仓库扩展 `render_figure.py` 并同步 `measure.py` 的检查——
workspace 里的技能副本改了不会回流。

## 常见修改示例

```jsonc
// 用户："色标改到右下角、竖直、长 6cm、厚 0.4cm"
"elements": [{
  "id": "cbar", "type": "colorbar",
  "anchor": "BR",
  "offset_cm": [-0.6, 0.6],       // 距右边 0.6、距下边 0.6（框内）
  "size_cm": [0.4, 6.0],          // [宽, 高]，高>宽 → 竖排
  "cpt": {"base": "geo", "range": [-8000, 8000, 1000]}
}]

// 用户："标题太大" → figure.title_font_pt: 10 → 9
// 用户："比例尺改 500km" → elements[].length_km: 500，然后跑 preflight 确认 R6 仍通过
```

## 第二通道：直接改生成脚本

plan 字段表达不了、或用户就要在这份代码上动手时，改 `build/plot.py` 而不是 plan：

1. **实验先复制**：`cp build/plot.py build/proto/plot_<tag>.py`
   （重跑 renderer 会覆盖 `build/plot.py`；原型留在 `build/proto/`，不占交付名）
2. 改完直接 `python build/proto/plot_<tag>.py`。脚本自己写 `steps/`、`manifest.json`、
   `out.pdf`，所以照常跑 measure；再跑一次
   `${CLAUDE_SKILL_DIR}/../gmt_plot-plot/scripts/preview.py --manifest build/manifest.json`
   刷新差分图（生成脚本不依赖 PIL，预览是独立一步）
3. 在 `defects.json` 或交付说明里**写明“哪些改动不在 plan.json 里”**，否则下一轮
   preflight/render 会把它们冲掉
4. 如果这项手改以后还要用，回填：能进 plan 的进 plan，不能进 plan 的补
   `render_figure.py` 分支 + `measure.py` 检查，别让脚本副本成为唯一真源

**判定原则**：一次性、审美性、实验性的微调 → 手改脚本；会影响几何契约（anchor/offset/
size_cm/frame_cm）的改动 → 仍要走 plan.json，否则 measure 拿 plan 对照会报错。

## 诊断 Agent（涉及 GMT/PyGMT 参数不确定时）

本技能带一个诊断 Agent 提示词（`${CLAUDE_SKILL_DIR}/agents/gmt-diagnose.md`）：定位 plan 字段 →
对应 PyGMT 参数 → 查官方文档 → 给出精确改法。它放在技能目录里以保持技能自包含，**不是** Claude Code
注册的子代理——必须让 `general-purpose` agent 读取这个文件并按其中流程工作。

启动时机：
- 反馈涉及 PyGMT 参数而你不确定名称/语法
- 反馈提到某个模块行为不符合预期（例如"色标注记跑到左边了"）
- 上一轮修改后问题仍在，需要从文档确认根因

调用方式（每条反馈一个实例，可并行）：

```
Agent(
  description: "诊断: <一句话>",
  prompt: "读取 ${CLAUDE_SKILL_DIR}/agents/gmt-diagnose.md 并按其流程诊断。
## 输入
- feedback: <单条反馈>
- plan_path: plan.json
- target: <layer/element id 或 plan 字段路径>",
  subagent_type: "general-purpose"
)
```

## 执行流程

### 1. 存档当前版本

```bash
n=$(ls plan_v*.json 2>/dev/null | wc -l); v=$((n+1))
cp plan.json plan_v$v.json
cp build/out.pdf build/out_v$v.pdf
cp defects.json defects_v$v.json 2>/dev/null || true
```

### 2. 收集反馈

- 读 `defects.json`：FAIL 必改，WARN 视用户取舍
- 记录用户建议；读用户指定的建议文件
- 读 `build/visual_check.json`（如果有）：视觉自检发现的问题即使 measure 0 FAIL 也要处理
- 有独立复核时读 `build/review/review_findings.json`：fail 优先，warn 视性价比，
  info 只记录；先核对它是否与用户要求冲突
- 先用 defects 的 `step`/`id` 定位到 plan 的具体字段（measure 已做归因）；
  独立复核项按 `plan_path` / `dimension` 定位

### 3. 制定修改清单

```
## 修改方案
### 修改项 1: [问题] 
- 来源: defects.json G3 / 用户建议
- plan 字段: elements[cbar].offset_cm
- 现值 → 新值: [0,0] → [-0.6,0.6]
- 预期效果: G3 偏差 0 → <0.2cm
```

### 4. 改 json 并重跑全链路

```bash
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/preflight.py plan.json   # 必须先过
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plot/scripts/render_figure.py plan.json --outdir build
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-verify/scripts/measure.py --manifest build/manifest.json --plan plan.json --out defects.json
```

preflight 可能因新位置产生新冲突（贴框、与数据重叠的文字、比例尺长度），**以 preflight 为准调整**。

### 5. 验证

1. 新 `defects.json` 的 FAIL 数应为 0（或比上一轮少，且剩余项已向用户说明）
2. 先读 `defects.json` 的 `pdf_probe` / `log_audit` / `data_domain`，再看
   `build/preview/lowres/final.png`；文字可读性只在缺陷指向时看局部裁剪
3. 对照每条反馈逐项确认
4. 若用户反馈的是内容/审美而 measure 查不到（配色、投影观感），以用户确认为准

## 输出格式

```
## 修饰结果

### 反馈来源
- defects.json: [FAIL N / WARN M]（上一轮）
- visual_check.json / .md: [结构化销号 / 问题摘要]（如执行了视觉自检）
- 独立复核 review_findings.json: [fail N / warn M / info K]（如执行了独立复核）
- 用户建议: [有/无 - 摘要]

### 修改内容
- [修改项 1]: plan 字段 [旧值] → [新值]，复测 [通过/仍有偏差]
- [修改项 2]: ...

### 复测
- defects.json: FAIL N → 0（WARN M → K）
- 图件: build/out.pdf, build/out.png
- 生成脚本: build/plot.py（若走了第二通道，注明 build/proto/ 里的原型与 plan 的偏离项）
- 存档: plan_v<v>.json, build/out_v<v>.pdf
```

## 注意事项

- 不确定用户意图时先确认，再改
- 只改反馈相关的字段，保留其余内容
- **参数拿不准时用诊断 Agent 查文档，不要凭记忆猜**
- 修改前告知计划，获得认可再执行
- 大改（换投影、换数据）之后必须重跑 preflight，几何约束会变
