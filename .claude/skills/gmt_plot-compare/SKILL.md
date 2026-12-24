---
name: gmt_plot:compare
description: >
  可选的图件终审技能。0 FAIL 之后，把最终 PDF 渲染成 PNG，连同用户需求、
  plan 摘要和 measure 缺陷一起交给多模态模型审查，输出结构化的
  review_model.json / review_findings.json，作为 polish 的反馈来源。
  默认不跑；用户明确要求“让模型看一眼/终审/审美检查”时使用。
  触发场景：图件已通过 measure，需要内容语义、需求一致性或整体观感检查。
---

# GMT 图件终审技能（可选）

> **路径约定**：`${CLAUDE_SKILL_DIR}` 由 Claude Code 在加载时替换为本技能目录的绝对路径
> （即 `.claude/skills/gmt_plot-compare/`）。`scripts/...`、`agents/...` 相对它。

终审是**建议性**的，不是硬门。几何契约仍由 `gmt_plot:verify` 的 `measure.py` 判定；
终审只补它看不到的部分：内容语义、地理/数据表达、需求一致性、整体可读性。
模型给出的 `fail` 也要先转成 plan 修改，再走 preflight → render → measure 复核。

## 何时使用

- 已通过 measure（0 FAIL），用户要求“让模型看看”“终审”“审美/内容检查”
- 交付前想让另一个上下文独立看一遍图
- 用户对内容正确性有疑虑（数据、分类、标注含义）

默认关闭：多一次模型调用就多一份成本和延迟。**不要**在每轮 polish 后自动跑；
只在用户明确要求或项目开启终审时跑。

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

### 2. 启动终审 Agent

技能自带提示词 `${CLAUDE_SKILL_DIR}/agents/final-review.md`，它不是 Claude Code 注册的
子代理；让 `general-purpose` agent 读取并按其中流程工作：

```
Agent(
  description: "GMT 终审: <图名>",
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
终审是建议，不是门禁。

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

依赖：`pip install requests anthropic python-dotenv`（只有这条路径需要）。
它输出 Markdown 审阅报告；JSON 契约以 Agent 路径为准。API 路径的结论同样要人工
转成 plan 修改，不能直接当 defects.json 用。

## 反馈如何进入下一轮

`review_findings.json` 是 `gmt_plot:polish` 的反馈来源之一：

- `severity=fail`：优先处理，或由用户明确接受；
- `severity=warn`：视性价比处理；
- `severity=info`：只记录。

处理原则：

1. **先转成 plan 字段**：`plan_path` 有值就按它改；没有就按 `dimension` 找位置
   （content/data → 数据或 CPT；annotation → 图例/文字/色标；layout → anchor/offset/
   size/relations；requirement → 补元素或 acceptance；technical → 投影/尺寸/分辨率）。
2. **模型意见与用户需求冲突时，以用户为准**，把冲突摆给用户裁决。
3. **改完必须重跑** preflight → render → measure；终审不替代几何复核。
4. 如果模型指出数据/内容错误（如分类画错、区域缺失），先核对数据与
   `categorical` 审计结果，再决定是改 plan 还是改数据。

## 产物

| 文件 | 用途 |
|---|---|
| `build/review/final.png` | 终审看的图，也可交付给用户预览 |
| `build/review/review_packet.md` | 审查上下文（需求/计划/缺陷） |
| `build/review/review_model.json` | 模型原始结构化结论 |
| `build/review/review_model.md` | 可读版审阅报告 |
| `build/review/review_findings.json` | 校验/归一化后的反馈，polish 读它 |

## 错误处理

- 没有 `final.png`：先跑 `prepare_review.py`，不要直接把 PDF 塞给不支持 PDF 的模型。
- `review_model.json` 不存在：Agent 没有按契约写文件；重跑 Agent 并明确输出路径。
- 校验退出 1：按报错修 JSON；不要放宽校验器来“通过”。
- API 路径失败：检查依赖、`VISION_*` 环境变量和网络；失败不应阻断交付，
  记录“终审未执行”即可。