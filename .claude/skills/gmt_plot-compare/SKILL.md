---
name: gmt-plot-compare
description: >
  可选的图件独立复核技能。把最终 PDF 渲染成 PNG，连同用户需求、plan 摘要和
  measure 缺陷一起交给**独立上下文**的多模态 Agent 审查，输出结构化的
  review_model.json / review_findings.json，作为 polish 的反馈来源。
  正常流程不需要它：执行 Agent 在 pipeline 阶段四点一已做视觉自检；
  只有用户要求独立审计、交付背书，或执行 Agent 没有多模态能力时使用。
---

# GMT 独立复核（阶段卡，可选）

**审查包内容、Agent 提示词模板、外部视觉 API 备选路径见
`references/full-guide.md`。**

## 何时用

- 用户明确要求“换个模型/独立审一遍/独立复核（终审）”
- 交付背书、多人协作，需要独立于执行上下文的报告
- 执行 Agent 没有多模态能力

主流程 4.1 已做视觉自检；**不要用本技能替代或批量改视觉 PASS**。

## 三步

```bash
# 1. 生成审查包（确定性，不调用模型）→ build/review/
python3 ${CLAUDE_SKILL_DIR}/scripts/prepare_review.py \
    --manifest build/manifest.json --plan plan.json \
    --request request.md --defects build/defects.json --outdir build/review

# 2. 独立 Agent 看图，按 agents/final-review.md 写 review_model.json
#    Agent(description: "GMT 独立复核", subagent_type: "general-purpose",
#          prompt: "读取 <compare>/agents/final-review.md 并按其流程执行。
#          packet=build/review/review_packet.md, image=build/review/final.png,
#          review_json=build/review/review_model.json")

# 3. 校验并归一化
python3 ${CLAUDE_SKILL_DIR}/scripts/validate_review.py \
    build/review/review_model.json --out build/review/review_findings.json
```

没有多模态 Agent 时可跳过，并在交付说明写“独立复核未执行”；配置了视觉 API 的项目
可走 full-guide 的备选路径，但结论同样只是建议。

## 反馈处理

`fail` 优先改或由用户明确接受；`warn` 视性价比；`info` 只记录。要改的项按
`dimension`/`plan_path` 交给 polish，改完**重跑阶段三、四**，仍须 0 FAIL。
与用户需求冲突时以用户为准，把冲突摆给用户裁决。**复核是建议性旁路，不是硬门**，
不能把 measure 的 FAIL 说成通过。