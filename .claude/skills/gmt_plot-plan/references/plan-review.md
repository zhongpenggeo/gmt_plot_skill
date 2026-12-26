# 完整计划确认

确认界面是**完整的 `plan.md`**，不是 `plan.json` 摘要，也不是 JSON 片段。
`plan.json` 是机器真源；`plan.md` 由 `render_plan.py` 生成，用中文说明和
GMT/PyGMT 参数展示整张图。用户看完完整计划后回复“同意/确认”，或直接说
“色标改到左边、字号小一点”之类的修改意见。

## 生成与展示

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/preflight.py plan.json
python3 ${CLAUDE_SKILL_DIR}/scripts/render_plan.py plan.json --output plan.md
python3 ${CLAUDE_SKILL_DIR}/scripts/plan_review.py show plan.json
```

- `plan.md` 必须完整包含方案摘要、路线/fallback、画布与地图参数、数据与图层、
  版面与组件、验收项、preflight 状态和确认段。
- 地图参数同时写人类可读范围和 GMT/PyGMT 参数，例如
  `region=[105,125,3,25]` / `-R105/125/3/25`、`projection="M14c"` / `-JM14c`。
- 图层和组件给出 `fig.grdimage(...)`、`fig.coast(...)`、`fig.text(...)` 等参数摘要，
  或模板/手写脚本的关键参数；不要输出整段 JSON。
- `plan_review.py show` 只预览最新 `plan.md`。如果 `plan.md` 不存在或早于
  `plan.json`，命令会拒绝展示，避免确认过期计划。
- 有原生审批界面时使用原生审批；没有时由 Agent 完整展示文本，用户回复“同意”。

## 修改与重新确认

用户提出修改后，Agent 修改 `plan.json`，重新跑 preflight、重新生成 `plan.md`，
再完整展示一次。不要只发 diff、摘要或原始 JSON 给用户确认。

以下情况必须重新确认：

- 首次计划；
- 进入或改变 `template`、`handwritten` 渲染方式；
- 新增、删除或改变 `route.fallbacks` 的 `kind/target/reference`；
- 新增或删除顶层 `raw` 图层。

普通数值修改（范围、字号、偏移、尺寸、色标位置等）不要求重复确认；只要风险签名
不变，之前的确认仍然有效。

## 确认记录

用户明确同意后记录：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/plan_review.py record plan.json \
  --decision confirmed --note "用户确认；色标已改到左侧"
```

记录写在 `plan_review.json`，包含 `plan_sha256`、风险签名、确认人、时间、
触发原因和备注。它不替代 `plan.json`，也不进入交付脚本的运行时。

```json
{
  "version": 1,
  "plan_sha256": "<plan.json bytes sha256>",
  "risk_signature": {
    "render_mode": "template",
    "fallbacks": [
      {"kind": "template", "target": "", "reference": "gmt_plot-plot/references/templates/template_3d_surface.py"}
    ],
    "raw_layers": ["base"]
  },
  "status": "confirmed",
  "reviewed_by": "user",
  "reviewed_at": "2026-12-25T12:00:00Z",
  "required_because": ["first_plan", "fallback:template"],
  "note": "用户确认"
}
```

风险签名只包含：

- `render_mode`；
- fallback 的 `kind/target/reference`；
- 顶层 raw 图层 id。

`route.pattern`、`route.reference`、fallback 的 `reason/missing_capability` 和
`requires_visual` 不参与签名；它们变化只更新计划内容，不重复打断用户。

## 检查与可选门禁

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/plan_review.py check plan.json
python3 ${CLAUDE_SKILL_DIR}/scripts/plan_review.py check plan.json --require
python3 ${CLAUDE_SKILL_DIR}/scripts/preflight.py plan.json --require-review
```

- 没有 `--require` 时只报告状态，不阻断。
- 有 `--require` 时，缺记录、未确认、已拒绝或风险签名变化都退出 1。
- `plan_sha256` 变化但风险签名不变时仍通过，并提示“内容已更新”。
- `preflight.py --require-review` 用于人工测试；失败会写入 `REVIEW` FAIL，
  计入 `preflight.json` 的失败数。普通自动评测不加该参数。

人工测试建议顺序：先跑普通 preflight 清零 FAIL，再展示完整 `plan.md`，收到用户
确认后执行 `record`，最后用 `preflight.py plan.json --require-review` 作为进入
渲染阶段的门禁。
