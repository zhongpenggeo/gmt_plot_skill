# gmt_plot — GMT / PyGMT 地学绘图技能套件

> 计划先行、几何可测：plan.json → preflight → PyGMT 渲染 → PDF 测量。
> A Claude Code skill suite for geoscience figures. Plan first, then render, then measure the PDF.

**English abstract.** `gmt-plot` turns a plotting request into a numeric `plan.json`
(element anchors, offsets, sizes, fonts), checks it with rule-based preflight, renders it
with PyGMT into `build/gmt_plot.py` plus per-module PDF snapshots, and measures the output
PDF with PyMuPDF (page/frame size, colorbar bbox, anchor corners, declared element
relations, legend internals, font sizes, text overlap, text-over-data density). Repairs edit
`plan.json` numbers, never pixels. The generated script is a standalone deliverable; it does
not read `plan.json` at runtime. Implementation details: `.claude/skills/gmt_plot-pipeline/references/design.md`.

## 效果预览

`00_geological_map` 是评测集中最复杂的案例：22 MB OGR/GMT 地质多边形、按年代着色、岩性花纹叠加，以及两套图内图例。

<table>
  <tr>
    <td width="50%" align="center">
      <img src="assets/full_20261224/00_geological_map/result.png" width="480" alt="00_geological_map 技能生成图">
      <br><sub><b>技能生成</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="assets/full_20261224/00_geological_map/reference.png" width="480" alt="00_geological_map 参考图">
      <br><sub><b>参考图</b></sub>
    </td>
  </tr>
</table>

[查看全部 19 个案例的对比 →](docs/eval_full_20261224.md)

---

## 概述

`gmt_plot` 把绘图需求变成可测量的数字：需求 → `plan.json`（每个元素的锚点、偏移、尺寸、字号）→
规则化 preflight → PyGMT 渲染（逐模块快照）→ 对输出 PDF 做几何测量。修改落在 plan.json 的
数值上，而不是在图上挪像素。分类多边形（OGR/GMT）有独立的审计图层类型。

## 技能

| 技能（目录名 = 调用名） | 功能 |
|------|------|
| `gmt_plot-pipeline` | 全流程编排器；从这里开始 |
| `gmt_plot-plan` | 需求分析 → `plan.json` + `plan.md`，本地范例优先 |
| `gmt_plot-download` | 数据获取（GMT 远程、中国数据集、本地） |
| `gmt_plot-plot` | `render_figure.py` PyGMT 渲染 + 逐模块 PDF 快照 |
| `gmt_plot-verify` | `measure.py` PDF 几何测量 → `defects.json` |
| `gmt_plot-polish` | 反馈 → 改 `plan.json` → 重渲染 → 重测量 |
| `gmt_plot-compare` | *可选*。fresh context 独立复核，不是主流程必需 |

流程与各阶段的进入条件只在 `gmt_plot-pipeline/SKILL.md`；各技能自己的能力边界在自己的
SKILL.md，不在这里重复。

## 快速开始

```bash
# 1. 环境（GMT >= 6.5、PyGMT、PyMuPDF）
conda create -n gmt -c conda-forge gmt pygmt pymupdf python=3.12
conda activate gmt

# 2. 渲染 + 测量
python3 .claude/skills/gmt_plot-plot/scripts/render_figure.py plan.json --outdir build
python3 .claude/skills/gmt_plot-verify/scripts/measure.py \
    --manifest build/manifest.json --plan plan.json --out defects.json

# 3. 回归测试
python3 test/run_all.py

# 4. 在 Claude Code 中开始绘图
claude
# /gmt_plot-pipeline 绘制中国南海地区的 etopo 地形图，要求阴影，竖直色标放右下角
```

环境要求：GMT 6.5+、PyGMT、PyMuPDF、Python 3.10+；`pdftoppm`（Poppler）或 Ghostscript
用于 PDF 转 PNG 目视。视觉模型 API Key 只有 `compare` 的外部 API 备选路径才需要。

### 中文图上文字（可选）

GMT 6.0–6.7 没有原生中文支持；图上要写中文，需要先配好 Ghostscript 的 CID 字体链。
**这是用户环境，技能不代配、也不会自动改 `~/.gmt`**，由用户自己或让 agent 按社区文档配置
（后者属于用户环境改动，需你确认）。配置方法与版本注意事项以 GMT 中文社区为准：

- <https://docs.gmt-china.org/latest/chinese/>（总览）
- <https://docs.gmt-china.org/latest/chinese/unix/>（Linux/macOS）

配好后在 plan 里声明 `figure.cjk_ready=true` + `figure.cjk_font`。字体名必须是
`~/.gmt/PSL_custom_fonts.txt` 里注册的 `*-UniGB-UTF8-H`（如
`STSong-Light--UniGB-UTF8-H`），不是系统字体族名——GMT 会把 `Noto Sans CJK SC`
按空格拆成字体 `Noto` 和颜色 `Sans`。不想配置就把图上标签改成英文，内置范例全部是英文。

自查是否已配好：

- `gmt text -L` 能看到 `*-UniGB-UTF8-H` 字体；
- `~/.gmt/cidfmap` 与 `~/.gmt/PSL_custom_fonts.txt` 存在，且字体文件路径有效；
- Ghostscript 可用（`gs --version`）；
- 出一张中文测试 PDF，文字能正常显示且可选中复制（PNG 正常不代表 PDF 正常）。

## 目录结构

```
gmt_plot_skill/
├── .claude/skills/                  # ← 自包含：agent 运行时要读的东西都在这里
│   ├── gmt_plot-pipeline/
│   │   ├── references/{quickstart.md, design.md, walkthrough-scs.md, gmt-resources.md}
│   │   └── scripts/{checkpoint.py, finalize.py, preview.py}
│   ├── gmt_plot-plan/
│   │   ├── scripts/{preflight.py, render_plan.py, extract_style.py}
│   │   └── references/{layout-guide.md, projection-guide.md, cpt-guide.md,
│   │                   xy-axes-guide.md, plan.example.json, plan-examples/}
│   ├── gmt_plot-download/references/datasets.md
│   ├── gmt_plot-plot/
│   │   ├── scripts/{render_figure.py, ogr_gmt.py}
│   │   └── references/{pygmt-gotchas.md, templates/, handwritten_skeleton.py, ...}
│   ├── gmt_plot-verify/scripts/measure.py       # PDF → defects.json
│   ├── gmt_plot-polish/agents/gmt-diagnose.md
│   └── gmt_plot-compare/{scripts,agents}/       # 可选复核
├── cases/                           # 仅开发期：必须能失败的回归用例
├── test/                            # 仅开发期：端到端场景 + 契约/先验/文档一致性测试
├── GMT_demo/                        # 旧参考（已被走查文档取代）
└── README.md
```

**分发约定。** 技能是项目级、按目录分发的：把 `.claude/skills/` 单独拷走也必须能用。
SKILL.md 里的路径都以**该技能自己的目录**为基准，命令统一写 `${CLAUDE_SKILL_DIR}`
（Claude Code 加载时替换成绝对路径），相邻技能写成
`${CLAUDE_SKILL_DIR}/../gmt_plot-plot/scripts/...`。plan 阶段运行时引用的范例放在
`gmt_plot-plan/references/plan-examples/`，不放 `test/`；`cases/`、`test/`、`GMT_demo/`
是开发期产物，任何技能都不依赖它们。

## 中间产物

| 文件 | 阶段 | 说明 |
|------|------|------|
| `plan.json` | plan | 机器可读计划（位置 cm，字号 pt） |
| `plan.md` | plan | 由 `render_plan.py` 渲染的人读版，不要手改 |
| `preflight.json` | plan | 规则报告（FAIL 阻断渲染） |
| `build/gmt_plot.py` | plot | **生成的 PyGMT 源码，交付物，用户手改的就是它** |
| `build/out.pdf` | plot | 最终图（未裁边）。`media:"auto"` 页面=内容+边距；固定纸张居中 |
| `build/steps/NN_*.pdf` | plot | 逐模块快照，用于缺陷归因 |
| `build/preview/` | plot | 接触表 `contact.png` + 单层差分 `diff_NN_*.png` |
| `build/manifest.json` | plot | 快照 → 图层/元素 的映射，measure 依赖它 |
| `defects.json` | verify | FAIL/WARN 列表，带检查编号与归属 |
| `build/visual_check.md` | verify | 执行 Agent 自己看 `out.png` 后的视觉自检 |
| `build/finalize.json` | finalize | 交付门结果；READY 表示契约产物齐全 |
| `build/review/*` | 可选 | 独立复核的审查包、模型 JSON 与归一化反馈 |

## 契约与原理

- **HARD 约束**：布局在 plan.json 里是数字，画出来也必须是可测的数字。检查项、容差、
  测试策略和已知局限见 `.claude/skills/gmt_plot-pipeline/references/design.md`。
- **FAIL/WARN 边界**：FAIL 只留给“画不出来/用不了/违反已声明契约”；版式风格一律 WARN，
  用户明确要求时照写，不要为消 WARN 改小（`gmt-plot-plan` SKILL 第九步）。
- **交付脚本不读 plan.json**：不变量只在 `gmt_plot-pipeline/SKILL.md`「重要原则」7 定义，
  `finalize.py --rerun` 会在删掉 plan 链的副本里重跑脚本验证。
- **视觉自检必做**：measure 只判几何；执行 Agent 自己读 `build/out.png` 并把结论写进
  `build/visual_check.md`。独立复核（compare）默认关闭，结论只作建议。

## 手改脚本 / plan 表达不了时

`render_figure.py` 生成 `build/gmt_plot.py` 再执行它；该脚本可 `python build/gmt_plot.py`
独立重跑。自动排版不可能一次到位，交付物必须带这份脚本：每个图层/元素一段注释，用户复制成
`gmt_plot_hand.py` 后直接改。重跑 renderer 会覆盖它，要保留的改动回填 plan 或补渲染器分支。

渲染器不支持的版式：单项参数缺失写 `raw` 图层；3D/多面板/掩膜/纹理走
`gmt_plot-plot/references/templates/`；整图走 `handwritten_skeleton.py`。能力边界与模板清单
只在 `gmt_plot-plot` 技能里，README 不重复。

## 可用数据源

- **GMT 远程数据**：地形、重力、磁异常、地壳年龄、掩膜、卫星影像、行星数据
- **中国地学数据集**：CN-border、CN-faults、CN-block、geo3al、PB2002、global_tectonics、
  GADM、WSM_2025
- **其他**：详见 `gmt_plot-download/references/datasets.md`

## 开发与测试

```bash
python3 test/run_all.py        # 端到端案例 + 契约测试 + 先验/文档一致性
python3 test/check_contract.py # 渲染/测量契约
python3 test/check_prior.py    # 投影/CPT/对数轴先验与 guide 一致
python3 test/check_docs.py     # layout-guide 与 preflight 阈值一致
```

## 评测对比

评测在 Claude Code 中使用 `DeepSeek-V4.1-Flash`（INT8 量化）完成，模型需要具备视觉能力以执行渲染结果自检。
`full_20261224_j5` 批次的技能生成图与参考图逐案例对比见
[`docs/eval_full_20261224.md`](docs/eval_full_20261224.md)。

## version

- v0：初始版本，目前 skill 全部用中文编写的，便于修改，后期将全部修改为英文
- v1：去除用 VLM 反馈，测试效果很差还费钱，性价比不高，暂时方案是增强 plan，分配好各个地图要素的位置，同时保留 polish 技能用于用户反馈绘图存在的问题让 agent 去改。全自动变为半自动，因为实在做不到全自动
- v3：plan-first 的可测量绘图链路——`plan.json` → preflight → PyGMT 渲染 → PDF 几何测量；生成脚本独立交付且运行时不读 plan；补齐 3D、多面板、掩膜、纹理与手写脚本模板；视觉自检必做，独立复核可选；技能目录自包含，阈值以 preflight 为单一来源；增加 19 个案例的参考图对比与评测资产
