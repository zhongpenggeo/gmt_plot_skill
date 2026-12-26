---
name: gmt-plot-polish
description: >
  GMT 绘图流水线的修饰阶段。根据 defects.json、视觉证据和用户意见修改 plan/模板 CONFIG，
  重渲染并重测，直到 FAIL 清零或用户接受。通常在 gmt-plot-pipeline 内运行；只有用户明确
  要求“只修这一版/按这份反馈润色”时才单独使用。
---

# GMT 图件修饰（阶段卡）

**反馈→字段映射表、常见修改示例、诊断 Agent 和输出格式见
`references/full-guide.md`。**

## 循环

1. **存档当前版本**：复制 `plan.json`、`defects.json` 到 `plan_v<N>.json`、
   `defects_v<N>.json`（或 git），便于回退
2. **收集反馈**：`defects.json` 的 FAIL/WARN（按 `element` 定位）、
   `build/build_report.json`、视觉 evidence、用户意见
3. **制定修改清单**：每条写“现值 → 新值 / 预期效果”，一次只改一组相关字段
4. **改 plan 并重跑全链路**（一条命令）：
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-pipeline/scripts/closeout.py \
       --workdir . --render-plan plan.json
   ```
5. **验证**：FAIL 数应下降/归零；剩余项要向用户说明。视觉项重新 `--approve`；
   不要用旧证据蒙混

## 硬规则

- **改 json 不改图**：位置/字号/颜色/图层顺序优先改 plan 数值，让渲染器重画；
  只有渲染器表达不了时才改 `build/plot.py`（第二通道，见 full-guide）
- 每轮先看缺陷指向的 `preview/diff_NN_<id>.png`，确认改动只影响目标图层
- 同一审美参数连试 3 次仍不满意 → 保留当前版本，把残留写进视觉 evidence，继续交付
- plan 改动会触发 preflight；新位置可能带来贴框/重叠/比例尺新冲突，以 preflight 为准
- 需求冲突或 GT/PyGMT 参数不确定时，先按 pipeline §0.1 查文档或调用诊断 Agent
  （`agents/gmt-diagnose.md`），不要瞎试参数矩阵

详细字段映射和示例见 `references/full-guide.md`；几何容差与检查项见
`../gmt_plot-verify/references/full-guide.md`。