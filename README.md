# gmt_plot — GMT Geoscience Plotting Skill Suite

> A Claude Code skill suite for automated geoscience figure plotting with GMT / PyGMT.
> 计划先行、几何可测：plan.json → preflight → PyGMT 渲染 → PDF 测量。

[中文](#中文) | English

---

## English

### Overview

`gmt_plot` automates geoscience figure production: requirements → `plan.json` (every element's
anchor, offset, size, font) → rule-based preflight → PyGMT rendering with per-module snapshots →
geometric measurement of the output PDF (frame, colorbar, legend anchors, font sizes, text overlap,
text-over-data density). Repairs edit `plan.json` numbers, not pixels.

### Skill Architecture

```
User Input → [1. plan + preflight] → [2. download] → [3. plot (PyGMT)]
                                  → [4. verify (measure PDF)] → [5. polish]
                                             │ FAIL ↑              │
                                             └──── re-render ─────┘
```

| Skill | Purpose |
|-------|---------|
| `gmt_plot:pipeline` | Full workflow orchestrator |
| `gmt_plot:plan` | Requirement analysis → `plan.json` + `plan.md`, local cases first |
| `gmt_plot:download` | Data acquisition (GMT remote, China datasets, local) |
| `gmt_plot:plot` | PyGMT rendering via `render_figure.py`, per-module PDF snapshots |
| `gmt_plot:verify` | PDF geometry measurement via `measure.py` → `defects.json` |
| `gmt_plot:polish` | Feedback → edit `plan.json` → re-render → re-measure |
| `gmt_plot:compare` | *Deprecated.* Vision-model review; kept for manual use only |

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
- Vision-model API key: only for the deprecated `compare` skill

### Directory Structure

```
gmt_plot_skill/
├── .claude/skills/
│   ├── gmt_plot-pipeline/           # Orchestrator + GMT module/CPT reference
│   ├── gmt_plot-plan/
│   │   └── scripts/{preflight.py, render_plan.py}
│   ├── gmt_plot-download/
│   │   └── references/datasets.md   # Data catalog
│   ├── gmt_plot-plot/
│   │   └── scripts/render_figure.py # plan.json → PyGMT, snapshots
│   ├── gmt_plot-verify/
│   │   └── scripts/measure.py       # PDF → defects.json
│   ├── gmt_plot-polish/
│   │   └── agents/gmt-diagnose.md
│   └── gmt_plot-compare/            # Deprecated (vision model)
├── cases/                           # Curated regression cases (passing)
├── test/                            # End-to-end scenarios with expect.json
├── GMT_demo/                        # Legacy bash demo (pre-PyGMT)
└── README.md
```

### Workflow Files

| File | Stage | Description |
|------|-------|-------------|
| `plan.json` | plan | Machine-readable plan (positions in cm, fonts in pt) |
| `plan.md` | plan | Human-readable rendering of the plan |
| `preflight.json` | plan | Rule report (hard failures block rendering) |
| `build/out.pdf` | plot | Final figure (uncropped, absolute page coords) |
| `build/steps/NN_*.pdf` | plot | Per-module snapshots for defect attribution |
| `build/manifest.json` | plot | Step → layer/element mapping consumed by measure |
| `defects.json` | verify | FAIL/WARN findings with check id and owner |

### Available Data Sources

- **GMT Remote**: Earth relief, gravity, magnetics, crustal age, masks, satellite imagery, planetary data
- **China Geoscience**: CN-border, CN-faults, CN-block, geo3al, PB2002, global_tectonics, GADM, WSM_2025
- **Other**: see `datasets.md` for the full catalog with download URLs

---

## 中文

### 概述

`gmt_plot` 自动化地学图件生产：需求 → `plan.json`（每个元素的锚点、偏移、尺寸、字号）→
规则化 preflight → PyGMT 渲染（逐模块快照）→ 对输出 PDF 做几何测量（图框、色标、图例锚点、
字号、文字重叠、文字压数据）。修改落在 plan.json 的数值上，而不是在图上挪像素。

### 技能架构

```
用户输入 → [1.计划 plan.json + preflight] → [2.下载数据] → [3.渲染 PyGMT]
         → [4.校验 measure PDF] → [5.修饰 polish]
                    │ FAIL ↑            │
                    └──── 重渲染 ←──────┘
```

| 技能 | 功能 |
|------|------|
| `gmt_plot:pipeline` | 全流程编排器 |
| `gmt_plot:plan` | 需求分析 → `plan.json` + `plan.md`，本地案例优先 |
| `gmt_plot:download` | 数据获取（GMT 远程、中国数据集、本地） |
| `gmt_plot:plot` | `render_figure.py` PyGMT 渲染 + 逐模块 PDF 快照 |
| `gmt_plot:verify` | `measure.py` PDF 几何测量 → `defects.json` |
| `gmt_plot:polish` | 反馈 → 改 `plan.json` → 重渲染 → 重测量 |
| `gmt_plot:compare` | *已停用*。视觉模型审阅，仅供手工使用 |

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
- 视觉模型 API Key：仅 `compare`（已停用）需要

### 目录结构

```
gmt_plot_skill/
├── .claude/skills/
│   ├── gmt_plot-pipeline/           # 编排器 + GMT 模块/CPT 速查
│   ├── gmt_plot-plan/
│   │   └── scripts/{preflight.py, render_plan.py}
│   ├── gmt_plot-download/
│   │   └── references/datasets.md   # 数据目录
│   ├── gmt_plot-plot/
│   │   └── scripts/render_figure.py # plan.json → PyGMT，带快照
│   ├── gmt_plot-verify/
│   │   └── scripts/measure.py       # PDF → defects.json
│   ├── gmt_plot-polish/
│   │   └── agents/gmt-diagnose.md
│   └── gmt_plot-compare/            # 已停用（视觉模型）
├── cases/                           # 已验证的精选案例
├── test/                            # 带 expect.json 的端到端场景
├── GMT_demo/                        # 旧的 bash 演示（PyGMT 之前）
└── README.md
```

### 中间产物

| 文件 | 阶段 | 说明 |
|------|------|------|
| `plan.json` | plan | 机器可读计划（位置 cm，字号 pt） |
| `plan.md` | plan | 计划的人读版 |
| `preflight.json` | plan | 规则报告（FAIL 阻断渲染） |
| `build/out.pdf` | plot | 最终图（未裁边，绝对页面坐标） |
| `build/steps/NN_*.pdf` | plot | 逐模块快照，用于缺陷归因 |
| `build/manifest.json` | plot | 快照 → 图层/元素 的映射，measure 依赖它 |
| `defects.json` | verify | FAIL/WARN 列表，带检查编号与归属 |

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