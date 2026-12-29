---
name: gmt-plot-verify
description: >
  GMT 绘图流水线的测量阶段。用 PyMuPDF 把 PDF 当数据读，核对页面/图框/元素位置、
  字号、文字重叠、图例内部压字、3D 内容包围盒、raw 几何、投影/CPT/legend/比例尺语义与
  测量覆盖盲区，输出带来源指纹的 defects.json。通常在 gmt-plot-pipeline 内运行；
  只有用户明确要求“只测量/复查几何”时单独使用。
---

# GMT 图件校验（阶段卡）

**逐项断言、容差、边界和 JSON schema 见 `references/full-guide.md`；
这张卡只列命令、规则分组和交付关系。**

## 运行

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/measure.py \
    --manifest build/manifest.json --plan plan.json --out build/defects.json
```

前置：`build/` 有 `steps/*.pdf` 和 `manifest.json`，且 manifest 登记了 `plan.json`
（路径字符串即可）。没有 plan 时退出码 2。元素身份来自**检查点差分**：第 k 版 PDF
减第 k-1 版，新增文本/图像/矢量属于第 k 个检查点，不需要猜。

## 规则分组（完整表在 full-guide “检查项与容差”）

- **G1–G7 几何**：页面、图框/面板、色标 bbox、元素锚点与宽高、`relations` 间隙、
  raw `bbox_cm`；容差 0.15–0.25cm，超差 FAIL
- **G8 数据域**：网格覆盖/显示区 NaN/CPT 饱和、表格/震源机制落在 region；WARN
- **G9–G13 语义**：投影命令绑定+mapproject 探针、CPT 范围/分段/标签/哈希/端点三角、legend
  实际新增文字、比例尺 `-L` 长度/锚点/偏移/`+u` 单位；不一致 FAIL。有 `length_km`
  但未开 `unit` 时记 WARN。**审计器不导入渲染器**
- **L1–L4 日志**：GMT warning、error、psconvert 警告、实际命令与 plan 不一致
- **3D/T1–T4/D1 版面**：3D ink bbox、字号偏差、文字重叠、图例内部压字、标签压点、
  高密度格压字
- `coverage` 记录 `checked / visual_only / unverified`；不能把“未测量”写成“通过”

## 输出与门禁

`defects.json`（schema v2）每条带 `element_id/rule/expected/observed`，元素级缺陷带
`step` 与 `diff`（相对 `build/`）；顶层带 plan/manifest/PDF 指纹与 `pdf_probe`、
`log_audit`、`data_domain`、`semantic_audit`。退出码：有 FAIL 为 1，否则 0；
WARN 不改退出码。**0 FAIL 才可交付**。

修法：打开缺陷的 `diff`（红色是该步新画的内容）→ 需要整体版式时看
`preview/lowres/final.png` → 改 plan 对应字段 → 重跑 closeout。不要对累计 PDF
做心算定位，也不要把生成脚本当第一修改现场。内容语义/审美不在 measure 范围，
由 pipeline 4.1 视觉自检覆盖。

与 finalize 的关系：finalize 要求 measure 0 FAIL、`semantic_audit.json` 与当前
plan/manifest/PDF 指纹一致且四个证据块齐全；日志缺失只记 WARN，但日志里的 GMT error
仍是 FAIL。手写/模板脚本必须经 `closeout --run-script`（`GMT_VERBOSE=d`）运行，
否则 `RENDER_LOG` 只会是 `unverified`。
