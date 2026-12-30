---
name: gmt-plot-plan
description: >
  GMT 绘图流水线的计划阶段。把自然语言需求映射到机器可读 pattern 路由、plan.json、
  参考范例/模板、投影/CPT/多面板配置和 preflight 契约。通常在 gmt-plot-pipeline 内运行；
  只有用户明确要求“只做计划/改 plan/做图型选型”时才单独使用。
  默认先建议用户提供一张可选的风格与版式参考图；有图时提取色标、排版、字体、边框等
  要点并融入计划，最终视觉自检也按同一张图对照。
---

# GMT 绘图计划（阶段卡）

目标：产出可 preflight 的 `plan.json`、完整 `plan.md` 和用户确认。
**完整步骤、schema 表、范例、风格提取见 `references/full-guide.md`。**

开工时若用户还没给参考图，主动建议一次提供“风格与版式参考图”；用户不提供就继续。
参考图只对照风格与版式，用户文字中的内容与数据要求优先。

## 硬顺序

```bash
# 1. 选型：拿到可复制的 plan_skeleton / required_fields / pitfalls
python3 ${CLAUDE_SKILL_DIR}/scripts/route.py --list
python3 ${CLAUDE_SKILL_DIR}/scripts/route.py --show <pattern>

# 领域/数据格式检索：先找同类案例，再选 pattern
python3 ${CLAUDE_SKILL_DIR}/scripts/case_search.py --query "<图件关键词>" --limit 3
python3 ${CLAUDE_SKILL_DIR}/scripts/case_search.py --domain <domain> --subtype <subtype>

# 配色/CPT 检索：有颜色映射图层时先查推荐，再按实际数据改 range
python3 ${CLAUDE_SKILL_DIR}/scripts/cpt_lookup.py --query "<数据/图件关键词>" --limit 3
python3 ${CLAUDE_SKILL_DIR}/scripts/cpt_lookup.py --show <cpt_id> --json

# 2. 写 plan.json（先抄 skeleton，再改 region/layers/elements；有参考图时记录
#    meta.style_reference / meta.style_reference_notes）
# 3. 结构检查 + 计划可渲染性
python3 ${CLAUDE_SKILL_DIR}/scripts/render_plan.py plan.json --output plan.md
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plot/scripts/render_figure.py plan.json --check

# 4. preflight 硬门（退出码必须 0；默认写 preflight.json）
python3 ${CLAUDE_SKILL_DIR}/scripts/preflight.py plan.json --domain

# 5. 展示全文并确认
python3 ${CLAUDE_SKILL_DIR}/scripts/render_plan.py plan.json --output plan.md
python3 ${CLAUDE_SKILL_DIR}/scripts/plan_review.py show plan.json
python3 ${CLAUDE_SKILL_DIR}/scripts/plan_review.py record plan.json \
    --decision confirmed --note "<用户意见>"
```

## plan.json 必须回答

- `route`：pattern / reference / fallbacks；template/handwritten/raw 逐项解释缺失能力
- `meta.style_reference` / `meta.style_reference_notes`（可选）：参考图路径，以及提取的
  配色、排版、字体、边框、组件位置等要点；参考图只约束风格与版式
- `map`：region、projection、frame_cm（或 3D 的 perspective）
- `layers` / `elements`：数据层、色标、图例、比例尺、文字、插图；位置用 anchor +
  `offset_cm`/`size_cm`，字号显式；紧贴或堆叠的写 `relations`。比例尺必须写
  `length_km` + `unit: true`（生成 GMT `+u`；`label` 只是 `+l`，不是单位开关）
- `acceptance`：用户要求的验收项。每项必须有 `check.type`：
  `visual`（默认，需 text）、`relation`（需有效 ref）、`containment`（需元素 id）
- 中文绘制字段（frame/label/title/text 等）需 `figure.cjk_ready` + `cjk_font`
- 手写/3D/组合图也要最小 plan（render_mode + 图框/视角 + 验收项）；只有说明文字
  会被 R20 拒绝；没有 route 会被 R27 拒绝；schema 不合法会被 R19 拒绝

## preflight 语义

FAIL = 画不出来/用不了/违反已声明契约，必须改；版式类 WARN（图例 3–5cm、色标厚度、
字号比例）不必为消警改需求。`--fix` 只修 acceptance 结构；`--require-review` 是人工
门禁（自动评测不加）。最多改 3 轮，仍冲突交用户裁决。

## 输出

`plan.json`、`plan.md`（中文说明 + GMT/PyGMT 参数，不能是 JSON 摘要）、
`preflight.json`、`plan_review.json`（确认后）。

## 按需阅读（full-guide 章节）

`第零步` 风格参考提取 → `第一步` 需求分析 → `第二步` 检索参考/网络搜索 →
`第三步–第七步` 数据/模块/色标/组件/位置 → `第八步` plan 输出 → `第九步` preflight →
`第十步` 完整确认。图型/投影/版式细节在 `references/pattern-catalog.md`、
`projection-guide.md`、`layout-guide.md`、`cpt-guide.md`；领域分类和案例检索见
`references/case-retrieval.md`。
