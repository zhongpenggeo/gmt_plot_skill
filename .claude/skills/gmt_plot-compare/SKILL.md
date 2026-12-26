---
name: gmt-plot-compare
description: >
  可选的图件独立复核技能。把最终 PDF 渲染成 PNG，连同用户需求、plan 摘要和
  measure 缺陷一起交给**独立上下文**的多模态 Agent 审查，输出结构化的
  review_model.json / review_findings.json，作为 polish 的反馈来源。
  正常流程不需要它：执行 Agent 在 pipeline 阶段四点一已做视觉自检；
  只有用户要求独立审计、交付背书，或执行 Agent 没有多模态能力时使用。
---

# GMT 图件独立复核技能（可选）

> **路径约定**：`${CLAUDE_SKILL_DIR}` 由 Claude Code 在加载时替换为本技能目录的绝对路径
> （即 `.claude/skills/gmt_plot-compare/`）。`scripts/...`、`agents/...` 相对它。

独立复核是**建议性**的，不是硬门。几何契约仍由 `gmt_plot-verify` 的 `measure.py` 判定；
它只补 measure 看不到的部分：内容语义、地理/数据表达、需求一致性、整体可读性。
模型给出的 `fail` 也要先转成 plan 修改，再走 preflight → render → measure 复核。

## 先判断：是否需要独立复核

**正常流程不需要。** 执行 Agent 本身就有多模态能力，pipeline 的阶段四点一
要求它按 `build/inspect/summary.md` 的优先队列看图，并写结构化
`build/visual_check.json`（含 `reviewed_artifacts`）。`visual_check.md` 只是摘要。
这已经覆盖了“模型看图”的需求；再启动一个同模型、同上下文的复核 Agent 只会重复劳动。

只有以下情况才值得跑本技能：

- 用户明确要求“换个模型/独立审一遍/独立复核/交付背书”；
- 需要一份独立于执行上下文的报告（多人协作、审核留痕）；
- 执行 Agent 没有多模态能力（纯文本 harness），但有独立 reviewer 或视觉 API；
- 对执行 Agent 的自检结论不放心，需要 fresh context 反证。

默认关闭：多一次模型调用就多一份成本和延迟。**不要**在每轮 polish 后自动跑，
也不要用它替代 `build/visual_check.json`。

## 主路径：多模态 Agent（推荐，无需 API Key）

### 1. 生成审查包（确定性，不调用模型）

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/prepare_review.py \
    --manifest build/manifest.json \
    --plan plan.json \
    --request request.md \
    --defects defects.json \
    --outdir build/review
```

输出：

| 文件 | 内容 |
|---|---|
| `build/review/final.png` | 最终 PDF 渲染成 PNG（默认 150 dpi） |
| `build/review/contact.png` | 逐步接触表副本（若 `build/preview/contact.png` 存在） |
| `build/review/review_packet.md` | 需求 + plan 摘要 + measure 缺陷 + 输出契约 |
| `build/review/review_meta.json` | 上一步所有路径，供 Agent/脚本读取 |

`--request` 省略时会自动找 `request.md`、`plan.json` 同目录或当前目录的 `request.md`；
`--defects` 省略时找 `defects.json`。没有这些文件也能生成，但审查质量会下降。

### 2. 启动独立复核 Agent

技能自带提示词 `${CLAUDE_SKILL_DIR}/agents/final-review.md`，它不是 Claude Code 注册的
子代理；让 `general-purpose` agent 读取并按其中流程工作：

```
Agent(
  description: "GMT 独立复核: <图名>",
  prompt: "读取 ${CLAUDE_SKILL_DIR}/agents/final-review.md 并按其流程执行。
## 输入
- packet: build/review/review_packet.md
- image: build/review/final.png
- review_json: build/review/review_model.json
- review_md: build/review/review_model.md",
  subagent_type: "general-purpose"
)
```

Agent 会直接看 `final.png`，逐项检查内容/需求/标注/可读性/技术质量，
并写出严格 JSON。它不应修改 plan、不重渲染。

### 3. 校验并归一化

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/validate_review.py \
    build/review/review_model.json \
    --out build/review/review_findings.json
```

校验器会：

- 检查 `verdict / findings / severity / dimension` 结构；
- 把 `critical/error` 等别名归一为 `fail/warn/info`；
- 按 findings **重新计算 verdict**（模型不能一边列 fail 一边写 pass）；
- 输出 `review_findings.json`（含计数、分数、归一化 findings）。

退出码：0 合法，1 结构错误，2 仅当 `--strict` 且存在 fail。**默认不因 fail 退出非零**——
独立复核是建议，不是门禁。

## 备选路径：外部视觉 API

没有可用的多模态 Agent、但配置了视觉模型 API 时，可以用旧的
`scripts/compare_imag.py`。它把 `review_packet.md` 当作“计划”传入：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/compare_imag.py \
    build/review/final.png build/review/review_packet.md \
    build/review/review_report_v1.md --iteration 0 --output-dir build/review
```

需要环境变量（可在 `.env`）：

```bash
VISION_MODEL_NAME=claude-sonnet-4-6   # 或 gpt-4o / gemini-2.5-flash / kimi-k2
VISION_API_KEY=...                    # 或对应厂商的 ANTHROPIC_API_KEY / OPENAI_API_KEY ...
VISION_API_BASE=...                   # 可选：代理/网关
```

依赖：仓库根目录 `environment.yml` 已包含 `requests`、`anthropic`、`python-dotenv`；
只有外部 API 路径需要它们，导入保持延迟，不会阻断核心绘图流程。
它输出 Markdown 审阅报告；JSON 契约以 Agent 路径为准。API 路径的结论同样要人工
转成 plan 修改，不能直接当 defects.json 用。

## 反馈如何进入下一轮

`review_findings.json` 是 `gmt_plot-polish` 的反馈来源之一：

- `severity=fail`：优先处理，或由用户明确接受；
- `severity=warn`：视性价比处理；
- `severity=info`：只记录。

处理原则：

1. **先转成 plan 字段**：`plan_path` 有值就按它改；没有就按 `dimension` 找位置
   （content/data → 数据或 CPT；annotation → 图例/文字/色标；layout → anchor/offset/
   size/relations；requirement → 补元素或 acceptance；technical → 投影/尺寸/分辨率）。
2. **模型意见与用户需求冲突时，以用户为准**，把冲突摆给用户裁决。
3. **改完必须重跑** preflight → render → measure；独立复核不替代几何复核。
4. 如果模型指出数据/内容错误（如分类画错、区域缺失），先核对数据与
   `categorical` 审计结果，再决定是改 plan 还是改数据。

## 产物

| 文件 | 用途 |
|---|---|
| `build/review/final.png` | 独立复核看的图，也可交付给用户预览 |
| `build/review/review_packet.md` | 审查上下文（需求/计划/缺陷） |
| `build/review/review_model.json` | 模型原始结构化结论 |
| `build/review/review_model.md` | 可读版审阅报告 |
| `build/review/review_findings.json` | 校验/归一化后的反馈，polish 读它 |

## 错误处理

- 没有 `final.png`：先跑 `prepare_review.py`，不要直接把 PDF 塞给不支持 PDF 的模型。
- `review_model.json` 不存在：Agent 没有按契约写文件；重跑 Agent 并明确输出路径。
- 校验退出 1：按报错修 JSON；不要放宽校验器来“通过”。
- API 路径失败：检查依赖、`VISION_*` 环境变量和网络；失败不应阻断交付，
  记录“独立复核未执行”即可。
