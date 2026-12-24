# gmt_plot — GMT Geoscience Plotting Skill Suite

> A Claude Code skill suite for automated geoscience figure plotting with GMT / PyGMT.
> 计划先行、几何可测：plan.json → preflight → PyGMT 渲染 → PDF 测量。

[中文](#中文) | English

---

## English

### Overview

`gmt_plot` automates geoscience figure production: requirements → `plan.json` (every element's
anchor, offset, size, font) → rule-based preflight → PyGMT rendering with per-module snapshots →
geometric measurement of the output PDF (frame, colorbar, legend anchors, declared element
relations, legend internals, font sizes, text overlap, text-over-data density). Repairs edit
`plan.json` numbers, not pixels. Categorical OGR/GMT polygons get their own audited layer type.

### Skill Architecture

```
User Input → [1. plan + preflight] → [2. download] → [3. plot (PyGMT)]
                                  → [4. verify (measure PDF)]
                                  → [4.1 visual self-check (required)]
                                  → [4.2 finalize delivery gate] → READY → deliver
                                             │ missing artifact / FAIL
                                             → [5. polish] → re-render ──┘

Optional side path: [independent review, fresh context] → feedback to polish
```

`finalize.py` checks the canonical artifacts (`plan.json`, `preflight.json`,
`build/manifest.json` with a non-null plan, `defects.json`, `steps/`, the editable
script, `build/visual_check.md`, `build/out.pdf`). With `--rerun` it copies the workspace,
deletes the plan chain and reruns the script, so the deliverable must produce a fresh PDF
without `plan.json`; this is the same standalone rule the evaluator uses. It also promotes
a chosen prototype to `build/out.pdf` with `--promote`; experimental names such as
`test.pdf` are never deliverables.

`4.1` uses the executing agent's own multimodal reading of `build/out.png`; it adds no
model call. The optional independent review is off by default and only runs when the user
asks for a separate audit. The geometric gate is still 0 FAIL from `measure.py`.

| Skill | Purpose |
|-------|---------|
| `gmt_plot:pipeline` | Full workflow orchestrator |
| `gmt_plot:plan` | Requirement analysis → `plan.json` + `plan.md`, local cases first |
| `gmt_plot:download` | Data acquisition (GMT remote, China datasets, local) |
| `gmt_plot:plot` | PyGMT rendering via `render_figure.py`, per-module PDF snapshots |
| `gmt_plot:verify` | PDF geometry measurement via `measure.py` → `defects.json` |
| `gmt_plot:polish` | Feedback → edit `plan.json` → re-render → re-measure |
| `gmt_plot:compare` | *Optional.* Independent review in a fresh context; not required by the main flow |

### Quick Start

```bash
# 1. Environment (GMT >= 6.5, PyGMT, PyMuPDF)
conda create -n gmt -c conda-forge gmt pygmt pymupdf python=3.12
conda activate gmt

# 2. Render a plan and measure it
python3 .claude/skills/gmt_plot-plot/scripts/render_figure.py plan.json --outdir build
python3 .claude/skills/gmt_plot-verify/scripts/measure.py \
    --manifest build/manifest.json --plan plan.json --out defects.json

# 3. Run the regression suite
python3 test/run_all.py

# 4. Start plotting in Claude Code
claude
# /gmt_plot:pipeline plot topography of the South China Sea
```

### Prerequisites

- **GMT 6.5+** with **PyGMT** and **PyMuPDF** (conda-forge)
- **Python 3.10+**
- **Poppler** (`pdftoppm`) or Ghostscript: PDF → PNG for eyeballing (optional)
- Vision-model API key: only for the optional `compare` external-API fallback; the agent path
  uses the session's own multimodal capability

### Directory Structure

```
gmt_plot_skill/
├── .claude/skills/                  # ← self-contained: everything the agent reads
│   ├── gmt_plot-pipeline/
│   │   ├── references/gmt-resources.md
│   │   └── references/walkthrough-scs.md   # end-to-end walkthrough
│   ├── gmt_plot-plan/
│   │   ├── scripts/{preflight.py, render_plan.py, extract_style.py}
│   │   └── references/{layout-guide.md, plan.example.json, plan-examples/}
│   ├── gmt_plot-download/references/datasets.md
│   ├── gmt_plot-plot/scripts/{render_figure.py, ogr_gmt.py}
│   │   └── references/categorical-ogr-gmt.md
│   ├── gmt_plot-verify/scripts/measure.py       # PDF → defects.json
│   ├── gmt_plot-polish/agents/gmt-diagnose.md
│   └── gmt_plot-compare/{scripts,agents}/  # optional final review
│       # prepare_review.py / validate_review.py / final-review.md
├── cases/                           # dev-only: regression cases that must fail
├── test/                            # dev-only: end-to-end scenarios + examples sync
├── GMT_demo/                        # legacy reference (walkthrough supersedes it)
└── README.md
```

**Packaging.** Skills are project-level and must work when `.claude/skills/` is copied on its own:
every path a SKILL.md mentions is relative to its own directory (`.claude/skills/<skill>/`),
never to the repo root or the agent's cwd. Commands use `${CLAUDE_SKILL_DIR}`, which Claude Code
substitutes with the skill's absolute directory at load time (sibling scripts are reached as
`${CLAUDE_SKILL_DIR}/../gmt_plot-plot/scripts/...`). Therefore the plans an agent reads at runtime
live in `gmt_plot-plan/references/plan-examples/`, not in `test/`. `cases/`, `test/` and `GMT_demo/`
are developer artifacts and are not required by any skill.

### Workflow Files

| File | Stage | Description |
|------|-------|-------------|
| `plan.json` | plan | Machine-readable plan (positions in cm, fonts in pt) |
| `plan.md` | plan | Human-readable rendering of the plan |
| `preflight.json` | plan | Rule report (hard failures block rendering) |
| `build/gmt_plot.py` | plot | **Generated PyGMT source — the deliverable users hand-edit** |
| `build/out.pdf` | plot | Final figure (uncropped). `media:"auto"` page = content + margins; fixed paper is centred |
| `build/steps/NN_*.pdf` | plot | Per-module snapshots for defect attribution |
| `build/preview/contact.png` | plot | Every snapshot tiled, labelled; one look at the whole build-up |
| `build/preview/diff_NN_*.png` | plot | Only what module NN added (red) over the faded previous step |
| `build/manifest.json` | plot | Step → layer/element mapping consumed by measure |
| `defects.json` | verify | FAIL/WARN findings with check id and owner |
| `build/visual_check.md` | verify | Executing agent's own visual check of `out.png` (content/readability/layout) |
| `build/finalize.json` | finalize | Delivery-gate result; READY means every contract artifact exists |
| `build/review/*` | optional | Independent-review packet, model JSON and normalised findings |

### How verification works (summary)

The PDF is treated as a structured document, not a picture:

1. **Per-module snapshots.** `render_figure.py` calls `savefig(crop=False)` after every layer and
   every element. Snapshot *k* minus snapshot *k−1* is exactly what module *k* drew, so each defect
   is attributed to an `id` without image recognition.
2. **Three extractors.** PyMuPDF yields text spans (text + bbox + font size), vector drawings
   (bbox/path/type) and raster images (bbox). All are converted to frame coordinates in cm with the
   origin at the frame's lower-left.
3. **Geometric assertions.** G1 page size, G2 frame size, G3 colorbar bbox, G4 anchor corner of
   legend/scalebar/north-arrow/inset, G5 element sizes, G6 declared element relations
   (`relations`/`acceptance`: measured gap and alignment between two element steps), T1 font sizes,
   T2 text overlap, T3 legend internals (children outside the frame, text over swatches, swatch
   overlap, row pitch), and D1 (text covering the densest 20 % of an 8×8 ink grid over the frame).
   The generated config also forces `MAP_FRAME_TYPE="plain"`; GMT 6.7's default `fancy` draws a
   checkerboard frame on rectangular projections. Plans containing CJK figure text must declare
   `cjk_ready` + `cjk_font` (preflight R16), or use English labels.
4. **Contract.** FAIL means the figure is unusable or contradicts a declared contract; WARN means a
   style/journal deviation or an auto-sized value. Preflight demotes style rules (legend 3–5 cm,
   colorbar thickness, font ratios, corner conventions, margins) to WARN; only physical errors,
   undeclared element overlaps, bad relations and broken page contracts stay FAIL. A deliberate
   10.5 cm legend is therefore accepted with a WARN, not rejected. Only 0 FAIL may ship; `--strict`
   promotes WARN to exit 1 when a project wants that gate.
5. **Adjustment loop.** `preview.py` (run automatically after rendering) rasterises the snapshots
   into `build/preview/`: a contact sheet plus one diff per step (previous step faded grey, new ink
   red). Every module-level defect in `defects.json` carries `step` and `diff` paths relative to
   `build/`, so locating a defect is one image read, not a comparison of N cumulative PDFs.

Full algorithm, tolerances and known limits: see the 中文 section **实现原理**.

### Visual self-check and optional independent review

The main flow does **not** delegate review to a separate model call. The executing agent is
already multimodal: after `measure.py`, stage 4.1 requires it to open `build/out.png`, check the
figure against `request.md`/`plan.json` (content, completeness, readability, layout, output),
and write `build/visual_check.md`. A visual problem sends the figure to polish even when measure
reports 0 FAIL. Case 00 round 3 is the evidence: all legend/pattern/water refinements came from
the agent reading the PNG and zoomed crops, not from a separate reviewer.

`gmt_plot:compare` is therefore an **optional independent review**, not a required stage. Use it
only when a fresh context is valuable (user asks for an independent audit, hand-off/sign-off, or
the executing agent has no vision):

1. `prepare_review.py` renders `build/review/final.png` and writes `review_packet.md`
   (request + plan summary + measured defects + JSON contract). No network call.
2. A separate multimodal agent reads `agents/final-review.md`, views `final.png`, and writes
   `review_model.json` (`verdict`, six scores, `findings[]` with severity/dimension/evidence/
   suggestion/plan_path).
3. `validate_review.py` normalises the vocabulary, recomputes the verdict from the findings,
   and writes `review_findings.json` for polish.

`fail` means "handle it or explicitly accept it", not "automatic delivery block". Turn findings
into `plan.json` edits, then re-run preflight → render → measure. If no agent is available, the
legacy API path (`compare_imag.py`, requires `requests`/`anthropic`/`dotenv` and `VISION_*` env
vars) can review the same packet and returns a Markdown report.

### Editing the generated script

`render_figure.py` does not draw directly: it emits `build/gmt_plot.py` and executes that file.
The script is standalone — `python build/gmt_plot.py` reproduces the figure (writing `out.pdf`,
`manifest.json` and `steps/` itself) with no dependency on the skill. Automatic layout is never
perfect, so the intended hand-off is: read the generated code (one commented block per layer and
element, with every parameter and value explained — anchor semantics, offset sign, size units,
colours, font sizes, CPT range), copy it (`cp build/gmt_plot.py gmt_plot_hand.py`), and tweak it.
The comments are part of the deliverable, not decoration: users should not need `plan.json` to
understand what a value does. Re-running the renderer
overwrites `build/gmt_plot.py`, so record any hand edit that is meant to persist — either back-port it
to `plan.json` or add a renderer branch — otherwise the next run silently drops it. After running a
hand-edited copy, re-run `preview.py --manifest build/manifest.json` to refresh the step diffs.

### When plan.json cannot express the figure

Ask the renderer what it supports instead of reading its source:

```bash
python3 .claude/skills/gmt_plot-plot/scripts/render_figure.py --list-support
python3 .claude/skills/gmt_plot-plot/scripts/render_figure.py plan.json --check --strict
```

Unknown plan keys now produce a warning (and fail under `--strict`); they are no longer silently
dropped. For gaps:

- **One layer or parameter** — add a `raw` layer to `plan.json`:
  `{"id":"x","type":"raw","code":"fig.meca(...)"}`. The code is emitted verbatim and snapshotted,
  but is not geometrically measured (preflight R17 WARN).
- **3D / panels / drape / patterns** — copy the matching script from
  `gmt_plot-plot/references/templates/` to `build/gmt_plot_hand.py` and edit its CONFIG block:
  `template_3d_surface.py`, `template_3d_bars.py`, `template_panels.py`, `template_patterns.py`.
  They write the same `steps/` + `manifest.json` + `out.pdf`, so measure/finalize keep working.
  Templates do **not** read `plan.json` at runtime: keep their CONFIG block in sync with the
  plan (`page_cm`, `frame_cm`, perspective, panel grid).
- **Whole composite figure** — copy `gmt_plot-plot/references/handwritten_skeleton.py` to
  `build/gmt_plot_hand.py`. A minimal `plan.json` is still required
  (`render_mode:"handwritten"`, `map.frame_cm` or `map.perspective`, one layout/acceptance item);
  the skeleton does **not** read it at runtime, so copy `page_cm`/`frame_cm`/font into CONFIG.
  `measure.py` measures against the plan, and `manifest.json` records its path.
- **Do not patch `render_figure.py` inside a workspace copy** — the change never returns to the
  repository and has no tests. Extend the real renderer only when a raw usage keeps recurring.

### Available Data Sources

- **GMT Remote**: Earth relief, gravity, magnetics, crustal age, masks, satellite imagery, planetary data
- **China Geoscience**: CN-border, CN-faults, CN-block, geo3al, PB2002, global_tectonics, GADM, WSM_2025
- **Other**: see `datasets.md` for the full catalog with download URLs

---

## 中文

### 概述

`gmt_plot` 自动化地学图件生产：需求 → `plan.json`（每个元素的锚点、偏移、尺寸、字号）→
规则化 preflight → PyGMT 渲染（逐模块快照）→ 对输出 PDF 做几何测量（图框、色标、图例锚点、
声明的元素关系、图例内部布局、字号、文字重叠、文字压数据）。修改落在 plan.json 的数值上，
而不是在图上挪像素。分类多边形（OGR/GMT）有独立的审计图层类型。

### 技能架构

```
用户输入 → [1.计划 plan.json + preflight] → [2.下载数据] → [3.渲染 PyGMT]
         → [4.校验 measure PDF] → [4.1 视觉自检（必做）]
         → [4.2 finalize 交付门] → READY → 交付
                    ↑ 缺件/FAIL/视觉问题 → [5.修饰 polish] → 重渲染 ──┘

可选旁路：[独立复核（fresh context，仅用户要求）] → 反馈给 polish
```

`4.1 视觉自检` 由执行 Agent 自己看 `build/out.png`，不额外调用模型；`4.5 独立复核`
默认关闭，只在需要独立审计时执行。几何门禁仍是 `measure.py` 的 0 FAIL。

| 技能 | 功能 |
|------|------|
| `gmt_plot:pipeline` | 全流程编排器 |
| `gmt_plot:plan` | 需求分析 → `plan.json` + `plan.md`，本地案例优先 |
| `gmt_plot:download` | 数据获取（GMT 远程、中国数据集、本地） |
| `gmt_plot:plot` | `render_figure.py` PyGMT 渲染 + 逐模块 PDF 快照 |
| `gmt_plot:verify` | `measure.py` PDF 几何测量 → `defects.json` |
| `gmt_plot:polish` | 反馈 → 改 `plan.json` → 重渲染 → 重测量 |
| `gmt_plot:compare` | *可选独立复核*。fresh context 审阅，不是主流程必需 |

### 快速开始

```bash
# 1. 环境（GMT >= 6.5、PyGMT、PyMuPDF）
conda create -n gmt -c conda-forge gmt pygmt pymupdf python=3.12
conda activate gmt

# 2. 渲染 + 测量
python3 .claude/skills/gmt_plot-plot/scripts/render_figure.py plan.json --outdir build
python3 .claude/skills/gmt_plot-verify/scripts/measure.py \
    --manifest build/manifest.json --plan plan.json --out defects.json

# 3. 跑回归测试
python3 test/run_all.py

# 4. 在 Claude Code 中开始绘图
claude
# /gmt_plot:pipeline 绘制中国南海地区的 etopo 地形图，要求阴影，竖直色标放右下角
```

### 环境要求

- **GMT 6.5+** + **PyGMT** + **PyMuPDF**（conda-forge）
- **Python 3.10+**
- **Poppler**（`pdftoppm`）或 Ghostscript：PDF 转 PNG 目视（可选）
- 视觉模型 API Key：仅 `compare` 的外部 API 备选路径需要；Agent 路径用会话自身的
  多模态能力，不需要额外 Key

### 目录结构

```
gmt_plot_skill/
├── .claude/skills/                  # ← 自包含：agent 运行时要读的东西都在这里
│   ├── gmt_plot-pipeline/
│   │   ├── references/gmt-resources.md
│   │   └── references/walkthrough-scs.md   # 端到端走查
│   ├── gmt_plot-plan/
│   │   ├── scripts/{preflight.py, render_plan.py, extract_style.py}
│   │   └── references/{layout-guide.md, plan.example.json, plan-examples/}
│   ├── gmt_plot-download/references/datasets.md
│   ├── gmt_plot-plot/scripts/{render_figure.py, ogr_gmt.py}
│   │   └── references/categorical-ogr-gmt.md
│   ├── gmt_plot-verify/scripts/measure.py       # PDF → defects.json
│   ├── gmt_plot-polish/agents/gmt-diagnose.md
│   └── gmt_plot-compare/{scripts,agents}/  # 可选独立复核
│       # prepare_review.py / validate_review.py / final-review.md
├── cases/                           # 仅开发期：必须能失败的回归用例
├── test/                            # 仅开发期：端到端场景 + 范例同步检查
├── GMT_demo/                        # 旧参考（已被走查文档取代）
└── README.md
```

**分发约定。** 技能是项目级、按目录独立分发的：把 `.claude/skills/` 单独拷走也必须能用。
所以 SKILL.md 里提到的所有路径都以**该技能自己的目录**为基准（`.claude/skills/<skill>/`），
既不是仓库根，也不是 agent 的工作目录。命令里统一写 `${CLAUDE_SKILL_DIR}`，由 Claude Code
在加载时替换成该技能目录的绝对路径；相邻技能写成
`${CLAUDE_SKILL_DIR}/../gmt_plot-plot/scripts/...`。plan 阶段运行时引用的范例因此放在
`gmt_plot-plan/references/plan-examples/`，而不是 `test/`；
`cases/`、`test/`、`GMT_demo/` 是开发期产物，任何技能都不依赖它们。

### 中间产物

| 文件 | 阶段 | 说明 |
|------|------|------|
| `plan.json` | plan | 机器可读计划（位置 cm，字号 pt） |
| `plan.md` | plan | 计划的人读版 |
| `preflight.json` | plan | 规则报告（FAIL 阻断渲染） |
| `build/gmt_plot.py` | plot | **生成的 PyGMT 源码，交付物，用户手改的就是它** |
| `build/out.pdf` | plot | 最终图（未裁边）。`media:"auto"` 页面=内容+边距；固定纸张居中 |
| `build/steps/NN_*.pdf` | plot | 逐模块快照，用于缺陷归因 |
| `build/preview/contact.png` | plot | 全部快照的接触表，一眼看完整演进 |
| `build/preview/diff_NN_*.png` | plot | 上一步淡灰、本步新增墨迹标红，单层定位 |
| `build/manifest.json` | plot | 快照 → 图层/元素 的映射，measure 依赖它 |
| `defects.json` | verify | FAIL/WARN 列表，带检查编号与归属 |
| `build/visual_check.md` | verify | 执行 Agent 自己看 `out.png` 后的视觉自检（内容/可读性/版式） |
| `build/finalize.json` | finalize | 交付门结果；READY 表示契约产物齐全 |
| `build/review/*` | 可选 | 独立复核的审查包、模型 JSON 与归一化反馈 |

### 手改生成的脚本

`render_figure.py` 不是直接画图，而是**生成** `build/gmt_plot.py` 再执行它。这个脚本是独立可运行的
PyGMT 源码：`python build/gmt_plot.py` 就能自己写出 `out.pdf`、`manifest.json`、`steps/`，不依赖技能。
自动排版不可能一次到位，所以交付物里必须带这份脚本——用户读它（每个图层/元素一段注释，写明
anchor/offset_cm/size_cm 的来历），复制成 `gmt_plot_hand.py` 后直接改。注意重跑 renderer 会覆盖
`build/gmt_plot.py`：要保留的改动或回填 `plan.json`，或补进 renderer 分支，并在交付说明里列出
“哪些手改不在 plan 里”，否则下一轮会被静默冲掉。

### plan 表达不了时

先查渲染器能力，不要读源码猜：

```bash
python3 .claude/skills/gmt_plot-plot/scripts/render_figure.py --list-support
python3 .claude/skills/gmt_plot-plot/scripts/render_figure.py plan.json --check --strict
```

未知字段现在会打印 `WARN ... unknown key`（`--strict` 下退出 1），不再静默丢弃。缺口分三类：

- **分类多边形（OGR/GMT）**：用 `{"type":"categorical", "data":"...", "cpt":"...",
  "category_field":"GEN_GLG"}`。渲染器先审计 `@D` 属性归属（属于前一个 `>` 环，后续环继承），
  再把每个环转成 `> -G r/g/b` 分段；分类缺失可用 `cpt_aliases` 映射，找不到的环用
  `missing_colour` 兜底。审计可单独跑 `ogr_gmt.py --cpt ... --json ...`，详见
  `gmt_plot-plot/references/categorical-ogr-gmt.md`。
- **单个图层/参数**：在 `plan.json` 的 `layers` 里写 `raw` 图层，`code` 原样进入生成脚本并照常
  `snap()`；它不参与几何测量（preflight R17 WARN），交付时要说明。
- **3D / 多面板 / drape / 图案**：从 `gmt_plot-plot/references/templates/` 复制对应脚本为
  `build/gmt_plot_hand.py`，改顶部 CONFIG：`template_3d_surface.py`、`template_3d_bars.py`、
  `template_panels.py`、`template_patterns.py`。它们产出同样的 `steps/` + `manifest.json` +
  `out.pdf`，measure/finalize 照常工作；3D 用 `map.perspective`，面板用 `layout.panels`。
  模板运行时**不读** plan.json：CONFIG 里的页面、图框、视角、面板参数必须与 plan 对齐。
- **整张复合图**：复制 `gmt_plot-plot/references/handwritten_skeleton.py` 为
  `build/gmt_plot_hand.py`。仍然必须写最小 `plan.json`（`render_mode` + `map.frame_cm`
  或 `map.perspective` + 版面/验收项），但骨架运行时**不读**它：把 `page_cm`/`frame_cm`/
  字号抄进顶部 CONFIG；measure 按 plan 检查，manifest 只登记 plan 路径。
- **不要改 workspace 里的 `render_figure.py`**：改动不回流主仓库、没有测试。只有 raw 用法
  反复出现时，才回主仓库给渲染器补正式分支和 measure 检查。

### 视觉自检与可选独立复核

主流程**不**把审查外包给一次额外的模型调用。执行 Agent 本身就有多模态能力：
measure 之后，阶段 4.1 要求它打开 `build/out.png`，对照 `request.md` / `plan.json`
检查内容、完整性、可读性、版式与输出，并把结论写到 `build/visual_check.md`。
即使 measure 是 0 FAIL，视觉问题也要进入 polish。案例 00 第三轮就是证据：
图例紧贴、花纹可辨、海域留白这些修正，都是 Agent 自己读 PNG 和局部放大图发现的，
并没有另一个 reviewer 参与。

因此 `gmt_plot:compare` 是**可选的独立复核**，不是主流程必需。只有这些情况才值得跑：
用户要求独立审计/交付背书、多人协作需要留痕，或执行 Agent 没有视觉能力。

1. `prepare_review.py` 把最终 PDF 渲染成 `build/review/final.png`，并生成
   `review_packet.md`（用户需求 + plan 摘要 + measure 缺陷 + JSON 输出契约）。
   这一步是确定性的，不联网、不调模型。
2. 独立的上下文按 `gmt_plot-compare/agents/final-review.md` 看图，写
   `review_model.json`：`verdict`、六维评分、`findings[]`
   （`severity` fail/warn/info、`dimension`、`evidence`、`suggestion`、`plan_path`）。
3. `validate_review.py` 校验结构、归一化严重度/维度、按 findings 重算 verdict，
   输出 `review_findings.json` 交给 `gmt_plot:polish`。

`fail` 的含义是“处理它，或由用户明确接受”，不是自动阻断交付。处理方式仍是：
把反馈转成 `plan.json` 修改 → preflight → render → measure。没有 Agent 时，
可用 `compare_imag.py` 的外部 API 路径审同一份 packet（需要额外依赖和 `VISION_*` 环境变量），
它输出 Markdown，结论同样只是建议。

### 实现原理

整套流程只有一条硬约束：**布局在 plan.json 里是数字，画出来也必须是可测的数字**。
脚本链围绕这一条分工——preflight 算、render 画、measure 量、finalize 收口、polish 改回去。

```
plan.json
   │  preflight.py     纯算术，不碰 GMT：R1–R20 几何/字号/占用格/页面/中文预检/raw 提示/
   │                   relations 契约/计划契约（render_mode、frame 或 perspective、panels）
   ▼
render_figure.py      生成 build/gmt_plot.py 并执行，逐模块绘制、每模块后存一版 PDF
   │                  → build/gmt_plot.py + build/steps/NN_<id>.pdf + build/manifest.json
   │                  → preview.py 栅格化：contact.png + diff_NN_<id>.png
   ▼
measure.py            PyMuPDF 读 PDF 结构，按 manifest 逐步差分
   │                  → defects.json（FAIL/WARN + rule + element + step/diff）
   ▼
finalize.py           交付门：plan/preflight/defects/manifest/steps/脚本/visual_check/out.pdf
   │                  → build/finalize.json；--rerun 在删掉 plan 链的副本里重跑脚本；
   │                    --promote 可把原型收口为 build/out.pdf
   ▼
polish               改 plan 字段 → 重跑上面三步
```

#### 1. 一份坐标约定，三方各实现一遍

`plan.json` 里的元素位置统一写成：

```jsonc
{"id":"cbar", "type":"colorbar", "anchor":"BR",
 "offset_cm":[0.9,0.4], "size_cm":[0.3,11.0]}
```

语义：**元素的 `anchor` 角**落在「图框同名角 + offset_cm」处，y 轴向上，单位 cm。
`preflight.element_bbox`、`render_figure.element_bbox`、`measure.expected_bbox` 是同一套算术的
三份实现（刻意不共享模块：任何一份漂移，测试会立刻在 G3/G4 上炸出来）。
放图框外时 offset 要减元素自身尺寸——这是最容易错的一步（`test/global_seismicity` 的图例是 `-1.8` 而不是 `-0.8`）。

#### 2. 渲染：为什么要逐模块快照

`render_figure.py` 的主循环：

```python
for layer in plan["layers"]:
    draw_layer(fig, layer); snapshot(idx, layer["id"], layer["type"])
draw frame; snapshot(...)
for el in plan["elements"]:
    draw_element(fig, el, ...); snapshot(idx, el["id"], el["type"])
```

- PyGMT 的 `savefig` 是**累积**的：每一版都包含前面所有模块，所以第 k 版减第 k-1 版 = 第 k 个模块新增的文本/矢量/位图。这是元素归因的全部机制，不需要标签、不需要局部重绘。
- 每次 `savefig(..., crop=False)`，并 `pygmt.config(PS_MEDIA=...)`。`crop=True` 会把页面裁到内容边界，页面原点变化，绝对 cm 坐标全部失效。
- 页面策略：`figure.media="auto"` 时按图框/元素包围盒 + `page_margin_cm` 算自定义 `PS_MEDIA`；固定纸张则居中。开头显式 `fig.shift_origin(...)` 抵消 GMT 默认的一英寸页边距，页面左下角因此是已知绝对原点。
- `pygmt.config(MAP_FRAME_TYPE="plain")`：GMT 6.7 默认 `fancy`，矩形投影 + `af` 会画出棋盘格边框；这是 eval 案例 04 的直接缺陷。
- 中文预检：GMT 6.7 不会自动支持中文（只换字体仍乱码）。plan 的图上文字含中文时，必须声明 `figure.cjk_ready=true` + `figure.cjk_font`，否则 preflight R16 FAIL；内置范例改用英文标签。
- **受控子集**：渲染器只实现 `--list-support` 列出的键，plan 里多写的键会 WARN（`--strict` 失败），
  不再默默丢掉。单个缺口写 `raw` 图层（原样输出、不测量）；整图缺口用
  `references/handwritten_skeleton.py`，两者都保留 `manifest.json` + `steps/` + `out.pdf`，
  所以 measure 与交付检查仍有效。
- `manifest.json` 记录 `{plan, final, page_cm, steps:[{index,id,kind,file}]}`，measure 只认这个清单，不猜文件名。
- **快照的消费端**：渲染完自动调用 `preview.py`，把每一版栅格化，并以上一版为底生成差分图（新增墨迹红色、消失蓝色）。所有快照共用同一个 `PS_MEDIA`，页面尺寸完全一致，差分不需要配准。`build/preview/index.json` 是 `steps` 文件名到 PNG 的映射，measure 用它给缺陷附上 `diff` 路径。生成脚本本身不依赖 PIL；手改脚本后单独再跑一次 `preview.py`。

#### 3. 测量：把 PDF 当数据库

`measure.py` 对每一版快照做三件事：

| 提取器 | 得到什么 | 怎么比较 |
|---|---|---|
| `text_items` | 文本 span：`{text, bbox, size}`，键 = (text, bbox) | 集合差 → 本步新增的文字；判字号、重叠、压数据 |
| `drawing_items` | 矢量：`{bbox, items, type}`，"l" 线段分类成水平/垂直 | 集合差 → 本步新增的矢量；判锚点角与尺寸 |
| `image_items` | 位图 bbox | 集合差 → 本步新增的位图；色标条就是一张渐变位图 |

坐标统一用 `to_frame_cm()` 从 PDF 的「左上原点、y 向下」换到「图框左下原点、y 向上、cm」，
之后所有断言都在同一坐标系里做加减。

`defects.json` 里模块级条目还会带上 `step`（`steps/NN_<id>.pdf`）和 `diff`
（`preview/diff_NN_<id>.png`），路径相对 `build/`。这样“哪条缺陷 → 哪一层 → 看哪张图”
是一条直接链接，不需要对多张累计 PDF 做心算。

#### 4. 图框定位（G2 的前置）

图框不是靠找最大的黑框，而是**重建四条边**：

1. 收集所有水平/垂直线段（长度 > 页面宽/高的 8%），按坐标聚类；
2. 所有 x 簇 × y 簇两两组合，检查四条边是否被线段**并集覆盖**（`covered()`）；
3. 曲线投影（Robinson 等）没有直边 → 回退到全页最大绘制对象的包围盒；
4. 多个候选时取面积最大的一档（≥95%），再取其中**最小**的——`af`+`WSne` 会把框描两遍，
   两圈线相距约 0.1cm，外圈是笔宽撑出来的。

踩过的坑：GMT 会把每条边按刻度拆成多段，所以不能要求"一条线贯穿全边"；
双线框会让"相邻簇配对"永远配不到左右两边。这两条都写在 `test/README.md` 的问题清单里。

#### 5. 检查项

| 编号 | 断言 | 期望值来源 | 容差 | 级别 | 说明 |
|---|---|---|---|---|---|
| G1 | 页面尺寸 | 固定纸张的 `PS_MEDIA`；`auto` 用 `manifest.page_cm` | 2pt | FAIL | crop 没关、auto 页面算错时会立刻炸 |
| G2 | 图框宽高 | `map.frame_cm` | 0.20cm | FAIL | 投影高度估错、`-R` 不一致 |
| G3 | 色标 bbox 四边 | anchor/offset/size 推导 | 0.20cm | FAIL | 报 Δ(x0,y0,x1,y1) |
| G4 | 图例/比例尺/指北针/插图锚点角 | 同上 | 0.20cm | FAIL | 只比被钉住的坐标轴 |
| G5 | 图例宽、插图/指北针宽高 | `size_cm` | 0.25cm | FAIL | 渲染器显式设定的尺寸 |
| G5 | 图例高 | `size_cm` 估算 | 0.5cm 或 25% | WARN | GMT 自己定高，plan 只是估值 |
| G5 | 比例尺长度 | `length_km` / `span_km` | 10% | WARN | `span_km` 不准时误报 |
| G6 | 元素关系（对齐/堆叠间隙） | `relations` / `acceptance` | 0.15cm（可调） | FAIL | 只量矢量 bbox，不含文本；由 relation 定位的元素跳过 G4 |
| T1 | 字号 | `base_font_pt` / `title_pt` / `panel_label_pt` | 20% | WARN | 允许 plan 声明的标题字号 |
| T2 | 文字两两重叠 | 无 | 面积 2pt² | FAIL | 只测最终版面 |
| T3 | 图例内部：越界/文字压色块/色块互压 | 图例 step 自身矢量 | 面积 2pt² | FAIL | 按步+规则聚合成一条 |
| T3 | 图例行距 | 实测色块高度 | — | WARN | 行距 < 最大色块高度时提示 |
| D1 | 文字压高密度数据 | 8×8 墨迹网格 | 见下 | WARN | 只测独立 text 元素 |

G4 只比较**渲染器能精确控制的坐标轴**：`CTRL_SIZE` 声明每个元素哪些边是显式尺寸。
例如图例只控制宽度，那么只有宽方向（anchor 在 L/R）才做 FAIL 级比较，高度不判；
比例尺两个方向都不由 plan 定，只靠 `span_km` 折算给 WARN。
比例尺测量前会丢掉最大的那个矩形——GMT 给比例尺画的框比尺身大一圈。

**元素关系（G6）**：两个元素需要紧贴/堆叠时，在 plan 里写
`relations: [{id, a, b, type:"stacked", side:"above", align:"R", gap_cm:[0.05,0.15]}]`，
`a` 排在 `b` 之后。渲染器生成 `_stack_position(...)`，运行时先量 `b` 的实际 bbox 再放 `a`；
measure 用两个元素各自 step 的**矢量 bbox**（不含文本，避免页面标注平移污染）量间隙与对齐。
`acceptance: [{id, text, check:{type:"relation", ref:"..."}}]` 把用户要求逐条挂到关系上，
失败的缺陷会带 `acceptance` id；`check.type="visual"` 的条目（视角、纹理可辨性等几何判不了
的内容）在 `build/visual_check.md` 逐条销号。声明过的元素对不再按 R5“未声明重叠”报 FAIL。

**FAIL/WARN 的边界**：FAIL 只表示“画不出来/用不了/违反已声明契约”（页面、图框、越界、
未声明重叠、relation 非法、色标缺 label、中文未声明字体）；图例 3–5cm、色标厚度、字号比例、
四角惯例、贴框裕度、比例尺占比等**版式风格一律 WARN**。用户要求 10.5cm 图例时照写，
不要为了消 WARN 改小；手写/模板路线也必须有 plan，不存在 `plan: null` 的交付。
但 plan 是设计与测量记录，交付脚本运行时不得读取 `plan.json`；`finalize.py --rerun`
会在删掉 plan 链的临时副本里重跑脚本，验证它确实是独立可交付的。

#### 6. D1：文字压数据

1. 取**最后一个 frame 快照**（数据图层都已画完、修饰元素还没画），只统计它里面的矢量与文字；
2. 在主图框上切 8×8 格，每个对象按 bbox 中心计数一次；
3. 取格计数的 80 分位、并设绝对下限 5：`thr = max(p80, 5)`，超过 `thr` 的格子算"密集"；
4. 某个文字 bbox 有 >50% 面积落在密集格上 → WARN，每个元素聚合成一条；
5. 纯栅格底图（没有矢量要素）时所有格子都很低，检查自动弃权，不会乱报；
6. 元素可写 `"dense_ok": true` 显式豁免（需在 plan 里写理由）。

用分位数而不是 mean+σ：海岸线的墨迹高度偏斜，mean+σ 在正常地图上选不出任何格子。

#### 7. defects.json

```jsonc
{"plan":"plan.json", "fail":1, "warn":2,
 "defects":[
   {"severity":"FAIL", "rule":"G3", "element":"colorbar_elev",
    "message":"色标实际位置/尺寸与计划不符：Δ(x0,y0,x1,y1)=+0.00, -0.45, +0.00, -0.45 cm",
    "expected":[...], "observed":[...]},
   {"severity":"WARN", "rule":"D1", "element":"label_scs",
    "message":"文本 '南海海盆' 有 100% 面积压在高密度数据区", ...}
 ]}
```

`element` 直接对应 plan 里的 `id`，`rule` 对应本表的检查编号，polish 据此定位字段。
退出码：有 FAIL 为 1，否则 0；WARN 不改变退出码。

#### 8. 测试怎么保证"校验真的会失败"

- `cases/*/check.py --self-test` 会把 plan 的某个字段改掉 0.5cm 再测，**要求必须报出 G4/G3**；
  `coast_colorbar` 还会把标语移到 113°E,22°N 的密集格上，要求 D1 必须触发。
- `test/run_all.py` 用真实需求跑全链路，`expect.json` 精确声明 `preflight` / `render` /
  FAIL 数 / WARN 规则集合（多一条 WARN 也算不通过）。已知缺口写 `render:"unsupported"`，
  补上实现后该用例会立刻 FAIL，提醒更新预期。

#### 9. 已知局限

- 曲线投影的图框只能取包围盒，G2 是近似值；
- 渲染器不发射 subplot/3D/drape/pattern：这些走 `gmt_plot-plot/references/templates/`，
  仍要求 plan + preflight + measure + finalize；多面板的面板几何可测，但快照仍按整图归因；
- D1 只看矢量/文字墨迹，纯栅格底图的"数据密度"无法判断；
- 图例高度、比例尺长度由 GMT 自适应，plan 只能估，因此最多 WARN；
- 内容是否正确（数据、地质含义）不在测量范围内，仍需人看图。

### 可用数据源

- **GMT 远程数据**：地形、重力、磁异常、地壳年龄、掩膜、卫星影像、行星数据
- **中国地学数据集**：CN-border 国界、CN-faults 断层、CN-block 地块、geo3al 地质图、PB2002 板块边界、global_tectonics 全球构造、GADM 行政边界、WSM_2025 地应力
- **其他**：详见 `datasets.md` 完整目录（含下载 URL）

### version

- v0：初始版本，skill 全部用中文编写
- v1：去除 VLM 反馈（效果差且贵），改为强化 plan、预分配元素位置，保留 polish 供用户反馈；全自动改为半自动
- v2：主链路改为 PyGMT（`render_figure.py` / `measure.py` / `preflight.py`），审查对象由 PNG 改为 PDF；
  逐模块快照做缺陷归因；新增 `cases/` 与 `test/` 回归套件。文档同步改为 PyGMT 口径，
  `compare` 停用，`GMT_demo/` 仅作历史参考
- v3：preflight 风格规则降为 WARN、新增 relations/acceptance 与 G6/T3；分类 OGR/GMT 图层；
  主流程增加**必做视觉自检**（执行 Agent 自己读 `build/out.png`）；
  独立复核做成默认关闭的旁路：`prepare_review.py` 生成审查包 → 多模态 Agent 看图 →
  `validate_review.py` 归一化反馈 → polish，结论仅作建议
- v4：交付契约收紧。`plan.json` 对手写/模板路线也必需（R20）；preflight 默认写
  `preflight.json`；measure 支持四段线/`qu` 图框、多面板数量与间距、页面越界、3D 跳过
  G2/D1、逐元素字号；新增 3D/面板/图案模板与 `finalize.py` 交付门（含 `--promote`）
- v5：交付脚本与 plan 解耦。手写骨架和四个模板不再读取 `plan.json`：页面/图框/视角/
  面板参数写进 CONFIG，plan 只作为 preflight/measure/finalize 的设计记录，manifest 只登记
  路径字符串；`finalize.py --rerun` 改为在删掉 plan 链的临时副本里重跑，与测评器的
  standalone 判据一致