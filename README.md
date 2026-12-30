# gmt_plot — GMT / PyGMT 地学绘图技能套件

> 计划先行、几何可测：plan.json → preflight → PyGMT 渲染 → PDF 测量。
> A Claude Code skill suite for geoscience figures. Plan first, then render, then measure the PDF.

**English abstract.** `gmt-plot` turns a plotting request into a numeric `plan.json`
(element anchors, offsets, sizes, fonts), checks it with rule-based preflight, renders it
with PyGMT into `build/plot.py` plus compact PDF measurement checkpoints, and measures the output
PDF with PyMuPDF (page/frame size, colorbar bbox, anchor corners, declared element
relations, legend internals, font sizes, text overlap, text-over-data density). Repairs edit
`plan.json` numbers, never pixels. The generated script is a standalone deliverable; it does
not read `plan.json` at runtime. Implementation details: `.claude/skills/gmt_plot-pipeline/references/design.md`.

## 效果预览

`00_geological_map` 是评测集中最复杂的案例：22 MB OGR/GMT 地质多边形、按年代着色、岩性花纹叠加，以及两套图内图例。

<table>
  <tr>
    <td width="50%" align="center">
      <img src="assets/full_20261225_j5/00_geological_map/result.png" width="480" alt="00_geological_map 技能生成图">
      <br><sub><b>技能生成</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="assets/full_20261225_j5/00_geological_map/reference.png" width="480" alt="00_geological_map 参考图">
      <br><sub><b>参考图</b></sub>
    </td>
  </tr>
</table>

[查看全部 19 个案例的对比（full_20261225_j5）→](docs/eval_full_20261225_j5.md)

---

## 概述

`gmt_plot` 把绘图需求变成可测量的数字：需求 → `plan.json`（每个元素的锚点、偏移、尺寸、字号）→
规则化 preflight → PyGMT 渲染（默认紧凑检查点）→ 对输出 PDF 做几何测量。修改落在 plan.json 的
数值上，而不是在图上挪像素。分类多边形（OGR/GMT）有独立的审计图层类型。

## 技能

| 技能（目录名 = 调用名） | 功能 |
|------|------|
| `gmt_plot-pipeline` | 唯一总入口：路线选择、流水线编排、视觉销号与 finalize 收尾 |
| `gmt_plot-plan` | 需求分析 → `plan.json` + 完整 `plan.md` 确认稿，本地范例优先 |
| `gmt_plot-download` | 数据获取（GMT 远程、中国数据集、本地） |
| `gmt_plot-plot` | `render_figure.py` PyGMT 渲染 + 紧凑测量检查点 |
| `gmt_plot-verify` | `measure.py` PDF 几何测量 → `defects.json` |
| `gmt_plot-polish` | 反馈 → 改 `plan.json` → 重渲染 → 重测量 |
| `gmt_plot-compare` | *可选*。fresh context 独立复核，不是主流程必需 |

流程与各阶段的进入条件只在 `gmt_plot-pipeline/SKILL.md`。各阶段技能是**一页阶段卡**
（入口、命令、产物、硬规则）；完整步骤与细节在各自的 `<skill>/references/full-guide.md`，
按需读取，不默认进上下文。

常用版式（单图、双图、多图、图中图、XY、投影、3D、掩膜/纹理）先用
`python3 .claude/skills/gmt_plot-plan/scripts/route.py --list` 查询机器注册表，
再用 `route.py --show <pattern>` 取可复制 `plan_skeleton` / `pitfalls`，再读
[图型与版式目录](.claude/skills/gmt_plot-plan/references/pattern-catalog.md)选路线，
再到同目录下的 `plan-examples/` 抄已验证结构；目录只做索引，投影/CPT/布局参数仍查各自指南。

五类可检索知识资产：

- 领域/案例：`gmt_plot-plan/scripts/case_search.py` 查一级领域、二级图型和 `case-index.json`。
- CPT/配色：`gmt_plot-plan/scripts/cpt_lookup.py` 查常用地形、波形、大地电磁、中性、地质图等 CPT 推荐，并验证本机可用性。
- 数据格式：`gmt_plot-plot/scripts/detect_format.py` 查 CSV/OGR/GMT/NetCDF/矢量等读取契约。
- 错误修复：`gmt_plot-pipeline/scripts/error_lookup.py` 查已观测错误族和修复动作。
- API：`gmt_plot-pipeline/scripts/api_probe.py` 查实时签名，或读按 PyGMT/GMT 版本生成的签名快照。

统一自检：

```bash
python3 .claude/skills/gmt_plot-pipeline/scripts/check_knowledge_assets.py
```

## 快速开始

```bash
# 1. 环境（GMT >= 6.5、PyGMT、PyMuPDF、Ghostscript、Pillow）
conda env create -f environment.yml
conda activate gmt

# 2. 一条命令：preflight + 渲染 + measure + inspect + finalize
python3 .claude/skills/gmt_plot-pipeline/scripts/closeout.py \
    --workdir . --render-plan plan.json

# 3. 看 build/inspect/summary.md，逐项填 build/visual_check.pending.json
#    再复制为 build/visual_check.json，最后跑最终门禁
python3 .claude/skills/gmt_plot-pipeline/scripts/finalize.py --workdir . --ensure --rerun

# 4. 在 Claude Code 中开始绘图
claude
# /gmt_plot-pipeline 绘制中国南海地区的 etopo 地形图，要求阴影，竖直色标放右下角
```

环境要求：GMT 6.5+、PyGMT、PyMuPDF、Python 3.10+；`pdftoppm`（Poppler）或 Ghostscript
用于 PDF 转 PNG 目视。`environment.yml` 是完整依赖真源；视觉模型 API Key（`VISION_*`）
只在可选的参考图风格提取和 `compare` 外部 API 路径需要。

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
│   ├── gmt_plot-pipeline/{SKILL.md,references/,scripts/}
│   ├── gmt_plot-plan/{SKILL.md,references/,scripts/}   # 含 domain-taxonomy / case-index
│   ├── gmt_plot-download/{SKILL.md,references/}
│   ├── gmt_plot-plot/{SKILL.md,references/,scripts/}   # 含 format-contracts + fixtures
│   ├── gmt_plot-verify/{SKILL.md,references/,scripts/}
│   ├── gmt_plot-polish/{SKILL.md,references/,agents/}
│   └── gmt_plot-compare/{SKILL.md,references/,scripts/,agents/}
├── assets/                          # 评测生成图与参考图
├── docs/                            # 评测对比等公开文档
├── environment.yml                  # 依赖真源
└── README.md
```

维护者的完整开发检出另含 `test/`、`cases/`、`GMT_demo/`；这些目录**不随技能包分发**，
发布用户不需要运行内部回归。测试真源只在维护者工作区，技能运行时不依赖它们。

**分发约定。** 技能是项目级、按目录分发的：把 `.claude/skills/` 单独拷走也必须能用。
SKILL.md 里的路径都以**该技能自己的目录**为基准，命令统一写 `${CLAUDE_SKILL_DIR}`
（Claude Code 加载时替换成绝对路径），相邻技能写成
`${CLAUDE_SKILL_DIR}/../gmt_plot-plot/scripts/...`。plan 阶段运行时引用的范例放在
`gmt_plot-plan/references/plan-examples/`：同技能裸 `scripts/`、`references/`、`agents/`
按技能根解析；`full-guide.md` 内的路径同样按技能根解析（文件顶部有说明）。
发布技能不得引用
`cases/`、`test/`、`GMT_demo/`。

## 中间产物

| 文件 | 阶段 | 说明 |
|------|------|------|
| `plan.json` | plan | 机器可读计划（位置 cm，字号 pt） |
| `plan.md` | plan | 由 `render_plan.py` 渲染的完整确认稿：中文说明 + GMT/PyGMT 参数，不要手改 |
| `preflight.json` | plan | 规则报告（FAIL 阻断渲染） |
| `plan_review.json` | plan | *可选*。人工确认记录（风险签名、确认人、时间、备注） |
| `build/plot.py` | plot | **生成的 PyGMT 源码，交付物，用户手改的就是它** |
| `build/out.pdf` | plot | 最终图（未裁边）。`media:"auto"` 页面=内容+边距；固定纸张居中 |
| `build/steps/NN_*.pdf` | plot | compact 检查点（frame/layout + raw + 元素），用于缺陷归因 |
| `build/preview/` | plot | 接触表 `contact.png` + 缺陷差分 `diff_NN_*.png` + `lowres/final.png` |
| `build/manifest.json` | plot | 快照 → 图层/元素 的映射，measure 依赖它 |
| `build/render.log` | plot | `GMT_VERBOSE=d` 的 stderr；辅助证据，缺失不阻断准确性门禁 |
| `build/log_audit.json` | verify | 渲染日志中的 GMT/psconvert warning、error 和命令偏差 |
| `build/semantic_audit.json` | verify | G9–G13：投影命令/独立探针、色标 CPT、legend 文字、比例尺命令、坐标注记 |
| `build/inspect/` | verify | 30 dpi 总览、接触表、缺陷 diff、局部裁剪与 `summary.md` |
| `defects.json` | verify | FAIL/WARN 列表，带检查编号与归属 |
| `build/visual_check.pending.json` | verify | 优先队列 + 去重 crop + 必看项；不会自动写 PASS |
| `build/visual_check.json` | verify | 结构化销号（PASS/evidence/reviewed_artifacts/PDF 指纹） |
| `build/visual_check.md` | verify | 人读摘要，不参与机器判定 |
| `build/finalize.json` | finalize | 交付门结果；READY 表示契约产物齐全 |
| `build/closeout.json` | finalize | 一键收尾状态：READY / VISUAL_PENDING / NOT_READY |
| `build/review/*` | 可选 | 独立复核的审查包、模型 JSON 与归一化反馈 |

人工测试时先运行 `plan_review.py show plan.json` 完整展示 `plan.md`，用户确认后记录
`plan_review.json`，再用 `preflight.py plan.json --require-review` 作为门禁。自动评测
不要求确认记录；完整流程见 `gmt_plot-plan/references/plan-review.md`。

## 契约与原理

- **HARD 约束**：布局在 plan.json 里是数字，画出来也必须是可测的数字。检查项、容差、
  测试策略和已知局限见 `.claude/skills/gmt_plot-pipeline/references/design.md`。
- **FAIL/WARN 边界**：FAIL 只留给“画不出来/用不了/违反已声明契约”；版式风格一律 WARN，
  用户明确要求时照写，不要为消 WARN 改小（`gmt_plot-plan` SKILL 第九步）。
- **交付脚本不读 plan.json**：不变量只在 `gmt_plot-pipeline/SKILL.md`「重要原则」7 定义，
  `finalize.py --rerun` 会在删掉 plan 链的副本里重跑脚本验证。
- **视觉自检必做**：measure 只判几何；`visual_inspect.py` 生成统一的 30 dpi 总览、
  去重局部裁剪、优先队列和 pending 清单，执行 Agent 看图后把结论写进
  `build/visual_check.json`，并列出实际打开过的 `reviewed_artifacts`
  （覆盖盲区还要有 artifact）。若计划里有 `meta.style_reference`，最后自检同时
  对照参考图的风格与版式；用户文字需求优先。独立复核（compare）默认关闭，
  结论只作建议。

## 手改脚本 / plan 表达不了时

`render_figure.py` 生成 `build/plot.py` 再执行它；该脚本可 `python build/plot.py`
独立重跑。自动排版不可能一次到位，交付物必须带这份脚本：每个图层/元素一段注释，用户复制成
`build/proto/plot_<tag>.py` 后直接改。重跑 renderer 会覆盖它，要保留的改动回填 plan 或补渲染器分支。

渲染器不支持的版式：单项参数缺失写 `raw` 图层；3D/多面板/掩膜/纹理走
`gmt_plot-plot/references/templates/`；整图走 `handwritten_skeleton.py`。能力边界与模板清单
只在 `gmt_plot-plot` 技能里，README 不重复。

## 可用数据源

- **GMT 远程数据**：地形、重力、磁异常、地壳年龄、掩膜、卫星影像、行星数据
- **中国地学数据集**：CN-border、CN-faults、CN-block、geo3al、PB2002、global_tectonics、
  GADM、WSM_2025
- **其他**：详见 `gmt_plot-download/references/datasets.md`

## 维护者说明

端到端案例、契约、路径和安全检查只存在于内部开发检出，不随发布包分发；发布用户不需要
这些目录或命令。维护者工作区通过 `test/run_all.py` 统一运行全部内部检查。

## 评测对比

评测在 Claude Code 中使用 `DeepSeek-V4.1-Flash` 完成，模型需要具备视觉能力以执行渲染结果自检。
最新 `full_20261225_j5` 批次（19 个案例、并发 5）流程完成 **15/19**、可交付 **15/19**；
失败集中在 3D（`06`、`07`）、图案拼版（`08`）和谱分析（`12`）。逐案例成图、参考图与
失败原因见 [`docs/eval_full_20261225_j5.md`](docs/eval_full_20261225_j5.md)。
上一批次 `full_20261224_j5` 保留在 [`docs/eval_full_20261224.md`](docs/eval_full_20261224.md)。

## version

- v0：初始版本，目前 skill 全部用中文编写的，便于修改，后期将全部修改为英文
- v1：去除用 VLM 反馈，测试效果很差还费钱，性价比不高，暂时方案是增强 plan，分配好各个地图要素的位置，同时保留 polish 技能用于用户反馈绘图存在的问题让 agent 去改。全自动变为半自动，因为实在做不到全自动
- v3：plan-first 的可测量绘图链路——`plan.json` → preflight → PyGMT 渲染 → PDF 几何测量；生成脚本独立交付且运行时不读 plan；补齐 3D、多面板、掩膜、纹理与手写脚本模板；视觉自检必做，独立复核可选；技能目录自包含，阈值以 preflight 为单一来源；增加 19 个案例的参考图对比与评测资产
