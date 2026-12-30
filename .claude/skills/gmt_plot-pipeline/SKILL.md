---
name: gmt-plot-pipeline
description: >
  GMT/PyGMT 科学制图的统一入口与完整交付流水线：图型路由、数据准备、plan/preflight、
  渲染、几何测量、视觉销号与 finalize 收尾。覆盖地图与非地图、单图/双图/规则或不规则多图/
  图中图、横竖色标、XY 剖面与多面板、全球/区域/极区/斜轴投影、3D 曲面/柱状/draped、
  掩膜/裁剪/纹理、OGR 分类等常见图件。
  触发场景：用户要求用 GMT 或 PyGMT 绘制任何科学图件，提到地形、重力、地震、剖面、
  速度场、频谱、三维地形、多面板组合，或只给数据与自然语言需求需要从零完成制图。
  其他 gmt_plot-* 技能是此流水线的阶段实现，不应与它竞争入口。
---

# GMT 地学绘图完整流程

> **路径约定**：`${CLAUDE_SKILL_DIR}` 在加载时替换为本技能目录（`.claude/skills/gmt_plot-pipeline/`）；
> `scripts/...`、`references/...` 相对它，`../gmt_plot-*/...` 是相邻技能。
> 相邻技能与 `references/` 里的路径一律**相对各自技能根目录**，不是相对你打开的文件。

主链路：**plan.json → preflight → PyGMT 渲染 → PDF 测量 → 视觉销号 → finalize**。
先把位置和字号定死，再画，再量；不靠事后看图猜问题。

## 0. 先落盘，再探索（硬顺序）

```bash
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/route.py --list
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/route.py --show <pattern>
```

`--show` 直接给出可复制的 `plan_skeleton`、`required_fields`、`commands`、`pitfalls`。
先抄 skeleton 再改 region/layers/elements，不要 grep 源码反推 schema。把
`route.pattern`、`route.reference`、`route.fallbacks` 写进 plan；没有 route 的 plan
在 preflight R27 失败，template/handwritten/raw 必须逐项解释 fallback。
**开工 5 次工具调用内必须写出 `plan.json` v0 并跑完 preflight**；计划可以后改，
但不允许“先在 `/tmp` 试到完美，最后补 plan”。任何只存在于 `/tmp` 的原型，
下一次调用必须复制进 `build/` 或丢弃。

分阶段时限、checkpoint 命令和四类常见返工见 `references/quickstart.md`。
模板/手写/3D 路线尽早把可运行版本落到 `build/plot.py`；单次渲染超过 2 分钟先降分辨率。

## 0.1 知识路由（技能加载 ≠ 知识加载）

本文件是入口，但不会自动把相邻技能正文带进上下文；**只有 Read 过的文件才算已有知识**。
按下表信号先 Read 再动手；不要只读前 100 行（关键节可能靠后）。

| 信号 | 先读 | 先做 |
|---|---|---|
| 图型/版式路线不明 | `route.py --list`，再读 `../gmt_plot-plan/references/pattern-catalog.md` 与匹配范例 | pattern/reference/fallbacks 写进 plan，再抄已验证结构 |
| 投影陌生、`Oa`/斜轴、跨经度、高纬、极区 | `../gmt_plot-plan/references/projection-guide.md`；斜轴加 `../gmt_plot-plot/references/oblique-mercator.md` | `render_mode: structured` + `closeout --render-plan`；不要用 `psbasemap` 试探 `-JOa` |
| 多面板/面板间距 | `../gmt_plot-plan/references/layout-guide.md` + plot 技能 subplot 段 | 结构化 `subplot`；渲染器支持时不要抄模板 |
| 色标/CPT 选择、位置/朝向/字号/端点三角 | `../gmt_plot-plan/scripts/cpt_lookup.py --query "<数据/图件>"`；`../gmt_plot-plan/references/cpt-guide.md` + `../gmt_plot-plot/references/pygmt-gotchas.md` §3 | 用返回的 `plan_spec` 作起点，按数据改 `range`；图层 `cmap` 与 `colorbar.cpt` 同 spec，改完重跑 |
| 图例压图/堆叠 | layout-guide 的 relations 段 + gotchas §4 | 写 `relations`，不要靠 `offset_cm` 硬堆 |
| 中文、上下标、图案、透明度 | gotchas §6；中文另见 preflight R16 | 声明 `cjk_ready`/`cjk_font`，或改英文 |
| 数据源、远程网格、海岸线/DCW | `../gmt_plot-download/references/datasets.md` | 优先 `@` 远程数据，`grdinfo` 核对范围 |
| 本地数据格式不明（CSV/OGR/GMT/NetCDF/矢量） | `../gmt_plot-plot/references/format-contracts/README.md`；先跑 `../gmt_plot-plot/scripts/detect_format.py <file>` | 按契约读列/分段/CRS，再写图层；不要先猜绘图参数 |
| 3D/掩膜裁剪/纹理/XY 多面板 | `../gmt_plot-plot/references/templates/README.md`（整份） | `render_mode: template` + 最小 plan，照模板 CONFIG 抄 |
| measure 报 G2/T1/T3/D1 | `../gmt_plot-verify/references/full-guide.md` 的检查项表 | 按缺陷 `diff` 定位图层，改 plan 数值 |
| finalize 缺件/找不到 PDF | 本文件 §4.2 + `scripts/checkpoint.py` | 补产物；只有 proto PDF 时先出 `build/out.pdf` |
| GMT/PyGMT 参数不确定/报错 | `references/help-lookup.md`：先 `scripts/error_lookup.py` 查错误族，再 `scripts/api_probe.py`/`api_doc.py`、`gmt <m> -?` | 一次查文档 + 一次最小验证；禁止参数矩阵 |

进入阶段三前至少 Read `../gmt_plot-plot/SKILL.md` 的分诊块（渲染器能力、斜轴/多面板入口）。

## 0.2 收敛纪律（先完整，再完美）

1. **完整图的定义**：`plan.json` + `preflight.json` + `build/out.pdf` +
   `build/manifest.json` + `build/defects.json` + `build/semantic_audit.json` +
   `build/preview/lowres/final.png` 存在且指纹一致，视觉项（如有）已销号。
   只有 PDF、只有 proto、或只有图框没有数据层，都不算完整图。
2. **时限**：5 次调用内落 plan + preflight；15 次内出第一张完整图（允许丑）；
   预算过半或 50 turns 仍未完整 → 冻结功能，只修 FAIL、内容错误和不可读文字。
3. **两击规则**：同一选项/模块连续失败 2 次就停手；按 §0.1 查文档或换渲染路线，
   路由后最多再做 1 次定向重试。禁止 3 组以上参数矩阵式试探。
4. **审美三试**：同一审美参数连试 3 次仍不满意，保留当前版本，把残留写进视觉
   evidence，继续交付。**不空图交付**：有声明的数据层却没画出来，preflight R25 会 WARN。
5. **升级条件**：需求冲突、数据缺失/凭证、两击并路由后仍失败 → 停手问用户，
   带上“已试什么 / 查到什么 / 卡在哪”。

### 0.2.1 `build/out.pdf` 一旦存在就可能被送评

评测器在会话结束（含预算截断）时复制**当时**的 `build/out.pdf` 作为交付物，
之后写出的新版不会再补送。因此：探索/修饰写 `build/proto/`；预算过半先把
`build/out.pdf` 修到 0 FAIL、无压字；重渲染后立刻 measure + finalize（同一条短命令）；
`finalize.py --promote <pdf>` 只用于把模板/手写版本提升为 `build/out.pdf`。

## 全流程概览

```
用户需求 → [1.plan.json + preflight] → [2.下载数据]
         → [3.closeout.py：渲染 + measure + inspect + finalize]
                                    ↓ 0 FAIL、视觉项已销号
                              READY → 交付
                                    ↓ 缺件 / FAIL / 视觉问题
                              [4.polish] ── 改 plan、重跑 3 ──┘
可选旁路：[独立复核（fresh context，仅用户要求）] → 反馈给 polish
```

`finalize` 只认 `plan.json`、`preflight.json`、`build/manifest.json`、
`build/defects.json`、`build/visual_check.json`、`build/out.pdf`；任一缺失或
FAIL 非零都不算交付。视觉自检由执行 Agent 看图完成，不额外调用模型；独立复核默认关闭。
设计取舍见 `references/design.md`；G/T/D 检查项与容差只在 verify 技能，这里不复制。
第一次用这套流程先读 `references/walkthrough-scs.md`（南海地形图完整走查）。

## 环境检查

```bash
conda activate gmt
gmt --version && gs --version
python3 -c "import pygmt, fitz; print(pygmt.__version__)"
```

四样缺一不可：GMT ≥6.5、**Ghostscript（`gs` 必须在 PATH）**、PyGMT、PyMuPDF。
仓库根目录 `environment.yml` 同时装 Pillow/Poppler 与可选视觉依赖。

## 阶段一：计划

调用 `gmt_plot-plan`。

1. 分析需求，含糊处问用户（区域、投影、色标、要突出的信息）。若用户尚未提供，
   主动建议一次提供“风格与版式参考图”（png/jpg/pdf，放在工作目录最佳）；用户不给
   就继续，不要把它变成硬门。参考图只对照配色、字体、边框、组件位置/疏密和整体
   观感，用户文字中的内容与数据要求优先。
2. 参考 `../gmt_plot-download/references/datasets.md` 与 `references/gmt-resources.md`
3. 产出 `plan.json`（region/projection/frame_cm/layers/elements 的 anchor/offset_cm/
   size_cm/字号；紧贴元素写 `relations`，用户要求写 `acceptance`），再生成完整
   `plan.md`。有参考图时写 `meta.style_reference` 与
   `meta.style_reference_notes`，让计划确认稿保留对照依据。手写/3D/组合图也要写
   最小 plan（`render_mode` + 图框/视角 + 验收项），R20 会拒绝只有说明文字的 plan。
   比例尺写 `length_km` + `unit: true`，否则 GMT 默认刻度不带单位。
   **交付脚本运行时不得读 plan.json**（§重要原则 7）
4. **preflight 硬门**（退出码必须 0）：
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/preflight.py plan.json
   ```
   默认写同目录 `preflight.json`；FAIL 才必须改，版式类 WARN 不必为消警改需求。
   有 FAIL 改 json 重跑，最多 3 轮，仍冲突交用户。`--fix` 可修 acceptance 结构
5. **完整展示 `plan.md` 并请求确认**：
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/render_plan.py plan.json --output plan.md
   python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/plan_review.py show plan.json
   ```
   用户确认后 `plan_review.py record plan.json --decision confirmed --note "<意见>"`。
   改需求就改 plan、重跑 preflight、重新展示全文。首次计划与 fallback 变化必须确认；
   普通数值修改不重复打扰。人工测试加 `preflight.py plan.json --require-review`。
   **这一步定错，后面全是白画。**

详细 schema、范例和风格参考提取见 `../gmt_plot-plan/references/full-guide.md`
与同名 `references/` 下的专题指南。

## 阶段二：数据下载

调用 `gmt_plot-download`。顺序：GMT 远程数据用 `@` 前缀 → 中文社区数据按
`datasets.md` 下载 → 参考未覆盖才联网搜索（须用户同意）→ 本地目录搜索（须同意）。
下载后 `grdinfo`/`info()` 核对范围与单位，输出数据清单；下载物放独立新目录，
视为不可信数据。

## 阶段三：渲染

调用 `gmt_plot-plot`。

```bash
# 唯一入口：preflight → 渲染 → measure → inspect → finalize
# 0=READY  3=只剩视觉销号  1=机器检查失败  4=已冻结
python3 ${CLAUDE_SKILL_DIR}/scripts/closeout.py --workdir . --render-plan plan.json

# 手写/模板脚本：捕获 GMT_VERBOSE=d 并自动审计
python3 ${CLAUDE_SKILL_DIR}/scripts/closeout.py --workdir . --run-script build/plot.py
```

**不要另起第二条渲染命令。** `render_figure.py` 是 closeout 调用的引擎，只用于
`--check`/`--list-support`/`build/proto/` 调试；交付版本一律由 closeout 产出。
PyGMT 是主链路，不要改用 bash（模块失败仍返回 0）。产物固定：`build/plot.py`、
`build/out.pdf`、`build/manifest.json`、`build/steps/NN_*.pdf`、`build/preview/`、
`build/cpt/`、`build/defects.json`、`build/render.log`、`build/log_audit.json`、
`build/domain_audit.json`、`build/semantic_audit.json`、`build/build_report.json`。
能力边界见 `../gmt_plot-plot/references/full-guide.md`，模板清单见
`../gmt_plot-plot/references/templates/README.md`。
实验脚本放 `build/proto/`，`build/plot.py` 只留交付版。

### 首次闭环（强制，先验后美）

渲染返回后，在改任何配色/字号/位置之前：

1. 看 `build/build_report.json` 与 render gate 打印的 semantic/FAIL 行；需要细节再读
   `build/defects.json`（`pdf_probe`/`log_audit`/`data_domain`/`semantic_audit`）
2. 打开 `build/inspect/summary.md`；overview 是 30 dpi，只判版式/配色/出界，
   不判文字可读性；细节看 `crop_<id>.png`（90 dpi）或 `diff_NN_<id>.png`（110 dpi）
3. 按 `visual_check.pending.json` 的 `priority[]` 处理；确认后用
   `visual_inspect.py --workdir . --approve <ID> --evidence '<看到的>'` 销号
   （自动写 PASS、PDF 指纹、viewed 文件和 `visual_check.md`）；没看过的保持 PENDING
4. 补完销号后重跑 `closeout.py --workdir .`（内含 finalize `--ensure`）；
   只有验证“脚本脱离 plan 可复现”才加 `--rerun`

先形成 plan→render→measure→inspect→visual→finalize 的完整闭环，再迭代。
斜轴（`Oa`）或多面板的第一选择同样是 `closeout --render-plan`；手写/模板只作兜底。
`checkpoint.py --stage render` 会把“只有 proto PDF、没有 out.pdf”判 NOT READY。

## 阶段四：校验、视觉自检、交付门

调用 `gmt_plot-verify`。`closeout` 已自动运行 measure；单独补测用：

```bash
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-verify/scripts/measure.py \
    --manifest build/manifest.json --plan plan.json --out build/defects.json
```

`manifest.json` 记录最终 PDF、steps 与检查点 id，measure 靠它把缺陷归因到
`steps/NN_<id>.pdf` 和 `preview/diff_NN_<id>.png`。检查项、容差和 FAIL/WARN 定义
只在 `../gmt_plot-verify/references/full-guide.md`（卡片只列分组）。**0 FAIL 才可交付**。修法：打开缺陷的 `diff`
（红色是该步画上去的内容）→ 需要整体版式时看 `lowres/final.png` → 改 plan 对应字段
→ 重跑阶段三。不要对累计 PDF 做心算定位，也不要把生成脚本当第一修改现场。

### 4.1 视觉自检（必做）

measure 只判几何，不判内容。0 FAIL 后仍要自己看图：内容（范围/数据/色标范围）、
完整性（标题/图例/色标/带单位的比例尺/指北针/插图/面板）、可读性（压字/遮挡/纹理）、
版式（留白/边框/刻度）、输出（裁边/分辨率/可打开）。用 `--approve` 逐项销号，
**不要手改 JSON**：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/visual_inspect.py --workdir . \
    --approve A1 --evidence "东南视角可见；城市点未被遮挡"
```

若 `plan.meta.style_reference` 存在，同时打开参考图与 `overview`/对应的 `crop`，
对照配色、字体、边框、组件位置/疏密和整体观感；只对照风格与版式，不要求复刻
参考图中的数据内容。销号时把参考图加入 `--reviewed`，并在 `--evidence` 中写明
“对照参考图：一致/差异……”。用户文字需求优先；明显差异进入阶段五处理。

一次一个 id，`--evidence` 必填；`--reviewed` 可显式列实际打开的文件，默认记该 id 的
crop 和 overview。visual acceptance 项与 coverage 的 `unverified`/`visual_only` 项
都必须销号；覆盖盲区另需存在的 `artifact`（默认最终 PDF）。发现问题 →
即使 measure 0 FAIL 也进入阶段五。这一步不额外调用模型；只有用户要求独立复核才走 4.5。

### 4.2 finalize 交付门（必做）

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/closeout.py --workdir .
# 仅验证“脚本脱离 plan 可复现”时：
python3 ${CLAUDE_SKILL_DIR}/scripts/finalize.py --workdir . --ensure --rerun
# 把探索原型提升为交付 PDF：
python3 ${CLAUDE_SKILL_DIR}/scripts/finalize.py --workdir . --ensure --rerun --promote build/proto3.pdf
```

`--ensure` 重建 `plan.md`/`preflight.json`，指纹未变时复用 `defects.json`；不会生成
plan 或渲染新图。它检查：plan 存在且被 manifest 登记、`preflight.json` 0 FAIL、
`defects.json` 0 FAIL 且同源、manifest 有 final 与全部 steps、`build/plot.py` 语法正确
且含 `savefig`、视觉 JSON 覆盖全部视觉项且指纹一致、PDF 可打开。结果写
`build/finalize.json`，closeout 合并为 `build/build_report.json`（日常只读它）。
`--rerun` 在临时副本删掉 plan 链重跑脚本，验证“脚本不读 plan”；`--promote` 只搬
最终 PDF，**交付文件永远是 `build/out.pdf`**。缺 plan/manifest 时补阶段，不要绕过。

## 阶段四点五（可选）：独立复核

正常流程不需要。仅在用户明确要求独立审计/交付背书/执行 Agent 无多模态能力时调用
`gmt_plot-compare`：生成 `build/review/` 审查包 → 多模态 Agent 写
`review_model.json` → `validate_review.py` 归一化。反馈按 `dimension`/`plan_path`
交给 polish，重跑阶段三、四；与用户需求冲突时以用户为准。复核是建议性旁路，
不能把 measure FAIL 说成通过。

## 阶段五：修饰

有 FAIL 或用户意见时调用 `gmt_plot-polish`：改 plan.json（位置、字号、颜色、图层
顺序），重跑阶段三，直到 0 FAIL 或用户接受剩余 WARN。每轮先看缺陷指向的 `diff`，
确认改动只影响目标图层。几何由 measure 判定，整体观感由 4.1 把关，最终取舍在用户。

## 重要原则

1. **阶段之间让用户确认**：计划确认后才下载，数据核对后才渲染，校验报告给用户看
2. **保存中间产物**：`plan.json`、`plan.md`、`preflight.json`、`build/out.pdf`（唯一
   交付 PDF）、`build/plot.py`、`build/manifest.json`、`build/steps/`、`build/preview/`、
   `build/defects.json`、`build/visual_check.json`、`build/visual_check.md`、
   `build/render.log`、`build/log_audit.json`、`build/domain_audit.json`、
   `build/semantic_audit.json`、`build/finalize.json`、`build/build_report.json`；
   人工确认另有 `plan_review.json`；独立复核另有 `build/review/`。不保留 PS
3. **安全性优先**：互联网下载和本地目录搜索必须先获用户同意
4. **文档查询**：参数不确定查 `api_probe.py`/`api_doc.py`/`gmt -?`；快照只作版本绑定索引，不要手写大 API 表
5. **错误处理**：PyGMT 异常里有底层 GMT ERROR，读它；先按
   `references/error-playbook.md` / `scripts/error_lookup.py` 查已验证错误族，
   未命中再回到 `api_probe.py`/`gmt -?`；最多重试 2 次再升级
6. **改 json 不改图**：修正优先落在 plan.json 数值上，让渲染器重画
7. **plan 是设计与测量记录，不是脚本的运行时配置**：`build/plot.py` 和模板脚本
   运行时不得读 plan.json，页面/图框/视角/字号必须抄进脚本 CONFIG，删除 plan 链后
   仍能独立重跑（`finalize.py --rerun` 验证）。这条不变量只在这里定义

> **兼容说明（唯一一处）**：旧工作区仍可用 `build/gmt_plot.py` 或
> `build/gmt_plot_hand.py` 作为交付脚本；新生成与文档的规范名一律是 `build/plot.py`。
