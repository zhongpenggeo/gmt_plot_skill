---
name: gmt-plot-pipeline
description: >
  GMT 地学绘图完整流程技能。一站式 GMT 绘图解决方案：需求分析、数据下载、
  PyGMT 渲染、几何校验、迭代修饰。当你需要绘制地学图件时应首先使用此技能。
  触发场景：用户要求绘制地形图、重力异常图、地震分布图、剖面图、三维地形图或任何
  地学数据可视化图件；用户提到 GMT、Generic Mapping Tools、PyGMT、地学绘图、地图绘制、
  地球物理数据可视化；用户想用 GMT 做科学制图。
---

# GMT 地学绘图完整流程

> **路径约定**：`${CLAUDE_SKILL_DIR}` 由 Claude Code 在加载时替换为本技能目录的绝对路径（即 `.claude/skills/gmt_plot-pipeline/`）。
> `scripts/...`、`references/...` 相对它；`../gmt_plot-*/...` 是相邻技能。
> 若运行环境未做替换，按本文件所在目录手动代入；**不要假设当前工作目录是技能目录**。

你是一个 GMT 地学绘图全流程专家。主链路是 **plan.json → preflight → PyGMT 渲染 → PDF 几何测量**：
先把位置和字号定死，再画，再量。不靠事后看图猜问题。

## 0. 先落盘，再探索（硬顺序）

**开工后 5 次工具调用内必须写出 `plan.json` v0 并跑完 preflight。** 计划可以先粗、后面再改，
但不允许“先把图在 `/tmp` 里试到完美，最后再补 plan”。

分阶段命令（0–5 / 6–15 / 16–25 次）、checkpoint 命令和四类常见返工**只在
`references/quickstart.md`**；知识路由见 §0.1，停手规则见 §0.2。底线：
任何只存在于 `/tmp` 的原型，下一次工具调用必须复制进 `build/` 或丢弃。

## 0.1 知识路由（技能加载 ≠ 知识加载）

本文件是入口，但**不会**自动把相邻技能的正文带进上下文；只有 Read 过的文件才算“已有知识”。
出现下表信号时，先 Read 对应文件，再动手。不要先 grep 关键词就下结论，也不要只读前
100 行——关键节可能靠后（`templates/README.md` 的斜轴入口在开头，其它文档不一定）。

| 症状 / 需求信号 | 先读 | 先做 |
|---|---|---|
| 投影陌生、`Oa`/斜轴、跨经度、高纬、极区 | `../gmt_plot-plan/references/projection-guide.md`；斜轴再读 `../gmt_plot-plot/references/oblique-mercator.md` | plan 写 `render_mode: structured`，直接跑 `render_figure.py`；不要用 `psbasemap` 连续试探 `-JOa` |
| `layout.panels`、多面板、面板间距 | `../gmt_plot-plan/references/layout-guide.md` + `../gmt_plot-plot/SKILL.md` 的 subplot 段 | 结构化 `subplot`；渲染器支持时不要抄模板 |
| 色标位置/朝向/厚度/字号 | `../gmt_plot-plan/references/cpt-guide.md` + `../gmt_plot-plot/references/pygmt-gotchas.md` §3 | 改 plan 的 `colorbar` 字段后重跑 |
| 图例压图、两个图例堆叠、图例内文字压色块 | `../gmt_plot-plan/references/layout-guide.md` 的 relations 段 + `../gmt_plot-plot/references/pygmt-gotchas.md` §4 | 写 `relations`，不要靠 `offset_cm` 硬堆 |
| 中文、上下标、图案、透明度 | `../gmt_plot-plot/references/pygmt-gotchas.md` §6；中文另见 preflight R16 | 声明 `cjk_ready`/`cjk_font`，或改英文 |
| 数据源、远程网格、海岸线/DCW | `../gmt_plot-download/references/datasets.md` | 优先 `@` 远程数据，下载后用 `grdinfo` 核对范围 |
| 三维视角/遮挡、掩膜裁剪、纹理、XY 多面板 | `../gmt_plot-plot/references/templates/README.md`（读整份） | `render_mode: template` + 最小 plan，照模板 CONFIG 抄 |
| measure 报 G2/T1/T3/D1 等 | `../gmt_plot-verify/SKILL.md` 对应检查项 | 按缺陷的 `diff` 定位图层，改 plan 数值 |
| finalize 缺件、找不到最终 PDF | 本文件阶段四点二 + `scripts/checkpoint.py` | 补产物；只有 `build/proto/*.pdf` 时先出 `build/out.pdf`，不要把调试框 promote 成交付物 |
| GMT/PyGMT 参数不确定或报错 | 先按 `references/help-lookup.md` 的离线阶梯：`gmt <module> -?` 落盘后按节读 → PyGMT `__doc__`；再查 `../gmt_plot-plot/references/pygmt-gotchas.md` | 一次查文档 + 一次最小验证；禁止参数矩阵；两次不成立就换路线或升级 |

进入阶段三前至少 Read `../gmt_plot-plot/SKILL.md` 的分诊块：它是渲染器能力、
斜轴/多面板路由的第一入口。路由后的第一动作是**回到渲染器或 plan**，不是继续手调探针。

## 0.2 收敛纪律（先完整，再完美）

**“完整图”的定义**：`build/out.pdf` + `build/manifest.json` + `build/defects.json` +
`build/preview/lowres/final.png` 同时存在，且 measure 已跑过。只有 `build/proto/*.pdf`、
或只有图框没有数据层，都不算。

1. **时限**：开工 5 次调用内落 plan + preflight；15 次内出第一张完整图（允许丑）；
   预算过半或 50 turns 仍未完整 → 冻结功能，只修 FAIL、内容错误和不可读文字。
2. **两击规则**：同一个 GMT 选项/模块连续失败 2 次，停止手调；按 §0.1 查文档，
   或换结构化渲染器/模板/手写骨架。路由后最多再做 1 次定向重试。
3. **参数问题先查文档**：按 `references/help-lookup.md` 的阶梯（`gmt <module> -?`
   落盘后读整节 → PyGMT `__doc__` → 技能参考）。一个问题最多 1 次查文档 +
   1 次最小验证；**禁止用 3 组以上参数组合做矩阵式试探**，那视为违反两击规则。
4. **审美三试**：同一个审美参数（色标位置、标题偏移、掩膜半径）连试 3 次仍不满意，
   保留当前版本，把残留写进 `visual_check.md`，继续交付。
5. **调试产物纪律**：探针先转 PNG 看；`build/proto/*.pdf` 看完即删；
   `build/out.pdf` 是唯一交付 PDF。`checkpoint.py --stage render` 会把
   “只有 proto PDF、没有 out.pdf”判 NOT READY。
6. **不空图交付**：`color_layers > 0` 或声明了色标却没有 `grdimage`/`grdview` 时，
   preflight R25 会 WARN；先把数据层画出来，再谈版式。
7. **升级条件**：需求冲突、数据缺失/凭证、两击并路由后仍失败 → 停手问用户，
   带上“已试什么 / 查到什么 / 卡在哪”一起问。

### 0.2.1 交付快照：`build/out.pdf` 一旦存在就可能被送评

评测器在会话结束（包括预算耗尽被截断）时，会直接复制**当时**的
`build/out.pdf` 作为 `deliverable.pdf`；之后由残留进程写出的新版不会再被补送。
case 11 就是这么丢掉最后那次“去掉压标题标签”的修复的：交付物是修复前的
版本，measure 仍是 1 FAIL。

因此：

- **探索/修饰不要写 `build/out.pdf`**：用
  `render_figure.py plan.json --outdir build/proto --script build/proto/plot.py`，
  在 `build/proto/` 里看图、试色标。确认要交付了，再对 `build/` 做一次最终渲染。
- **预算是硬边界**：到 50 turns 或预算一半时，先保证 `build/out.pdf` 是
  0 FAIL、标题/标签不压字；宁可少一个审美修饰，也不要让 finalize 落在
  可能被截断的长命令里。
- **重渲染后立刻 measure + finalize**，放在同一条短命令里；不要在
  `build/out.pdf` 已知有问题时去做 CPT、方向或版式的长试验。
- `finalize.py --promote <pdf>` 可把模板/手写/原型 PDF 提升为
  `build/out.pdf`；结构化路线的最终版仍应在 `build/` 里渲染一次，保证
  `manifest.json`、`defects.json`、`steps/` 与交付 PDF 同源。

## 全流程概览

```
用户需求 → [1.计划 plan.json + preflight] → [2.下载数据]
         → [3.渲染 render_figure.py] → [4.校验 measure.py]
                                          ↓ 0 FAIL
                                    [4.1 视觉自检（必做）]
                                          ↓
                                    [4.2 finalize 交付门] → READY → 交付
                                          ↓ 缺件 / FAIL / 视觉问题
                                    [5.修饰 polish] ── 改 plan、重跑 3–4 ──┘

可选旁路：[独立复核（fresh context，仅用户要求）] → 反馈给 polish
```

`finalize.py` 只认 `plan.json`、`preflight.json`、`build/manifest.json`、
`defects.json`、`build/visual_check.md`、`build/out.pdf` 这套规范产物；
只要有一个缺失或 FAIL 非零，就不算交付完成。

`4.1 视觉自检` 由执行 Agent 自己看图，不额外调用模型；`4.5 独立复核` 默认关闭，
只在用户明确要求独立审计时执行。两者都不改变“measure 无 FAIL 才交付”的几何门禁。

设计取舍（坐标约定、逐模块快照、图框重建、已知局限）见 `references/design.md`；
G/T/D 检查项与容差只在 verify 技能，这里不复制。

> 第一次用这套流程，先读 `references/walkthrough-scs.md`：南海地形图的完整走查，
> 每一步的命令、期望输出、常见 FAIL 与对应改法。

## 环境检查

```bash
conda activate gmt
gmt --version
gs --version
python3 -c "import pygmt, fitz; print('pygmt', pygmt.__version__, '| pymupdf', fitz.__doc__)"
```

四样缺一不可：GMT ≥6.5（色标 `-H`、`+m` 行为依赖版本）、**Ghostscript
（`gs`，PyGMT `savefig` 靠它转 PDF/PNG；不在 PATH 上时所有渲染在 S8 阶段
才报 `Cannot execute Ghostscript`）**、PyGMT、PyMuPDF（measure.py 读 PDF）。
未安装时：
- GMT：`conda install -c conda-forge gmt`
- PyGMT/PyMuPDF：`conda install -c conda-forge pygmt pymupdf`
- 或参考 https://docs.gmt-china.org/latest/install/

## 阶段一：计划（plan.json + preflight）

调用 `gmt_plot-plan`。

1. 分析需求；需求含糊处主动问用户（区域、投影、色标、要突出的信息）
2. 参考 `../gmt_plot-download/references/datasets.md`（数据源）与 `references/gmt-resources.md`（模块/CPT）
3. 产出 `plan.json`（机器可读：region、projection、frame_cm、layers、elements 的 anchor/offset_cm/size_cm、字号；
   紧贴/堆叠的元素写 `relations`，用户要求写 `acceptance`）并渲染 `plan.md`（人读版）。
   **没有 plan 的图不存在**：手写脚本、3D、组合图也要写最小 plan（`render_mode` +
   `map.frame_cm` 或 `map.perspective` + 版面/验收项），R20 会拒绝只有说明文字的 plan。
   plan 是设计与测量契约；**交付脚本运行时不得读取 plan.json**（见阶段三）
4. **跑 preflight 硬门**：
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/preflight.py plan.json
   ```
   退出码必须为 0。默认会在 plan 同目录写 `preflight.json`（finalize 要检查它）；
   不想写时显式加 `--no-json`。FAIL 只表示“画不出来/用不了/违反已声明契约”；图例 3–5cm、色标厚度、
   字号比例等版式风格只是 WARN，用户明确要求大图例时照写，不要为消 WARN 改需求或把 plan 留空。
   有 FAIL 就改 json 重跑（最多 3 轮），仍冲突交用户裁决
5. 让用户确认 plan.md。**这一步定错，后面全是白画**——位置/字号在 json 里改是几秒钟的事，
   在图上改要重画重测

## 阶段二：数据下载

调用 `gmt_plot-download`，按 `plan.md` 的数据需求查 `references/datasets.md`：

1. GMT 远程数据直接用 `@` 前缀（PyGMT 里同样写 `"@earth_relief_05m"`）
2. 中文社区数据按参考文件中的 URL 下载
3. 参考文件未覆盖的才需联网搜索（须用户同意）
4. 下载后用 `pygmt.grdinfo()` / `pygmt.info()` 核对范围与单位，**别把范围不符的网格丢给 grdimage**
5. 输出数据清单

安全原则：
- 互联网下载前必须告知用户并获同意
- 本地目录搜索前必须告知用户并获同意
- 下载物视为不可信数据，放独立新目录，路径作为参数传给脚本

## 阶段三：渲染（PyGMT）

调用 `gmt_plot-plot`。

```bash
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plot/scripts/render_figure.py plan.json --outdir build
```

- PyGMT 是主链路：**不要改用 bash 脚本**（bash 下模块失败仍返回 0，坏图被当成功）。
  渲染器是代码生成器：写出 `build/plot.py` 并执行它，这个脚本就是交付物
- 产物固定：`build/plot.py`、`build/out.pdf`、`build/manifest.json`、
  `build/steps/NN_*.pdf`、`build/preview/`、`build/cpt/`、`build/defects.json`
- 结构化 subplot（多面板）与 `grdview`/`plot3d`（3D）已有分支；掩膜、纹理、
  裁剪图等仍走模板或手写骨架，但**仍要求最小 plan**。能力边界、模板清单和注意事项见
  `../gmt_plot-plot/SKILL.md` 与 `../gmt_plot-plot/references/templates/README.md`
- 实验脚本放 `build/proto/`（`--script build/proto/<name>.py`），
  `build/plot.py` 只保留交付版本
- **调试产物**：`build/out.pdf` 是唯一交付 PDF，`build/proto/*.pdf` 看完即删（§0.2）
- **两击规则**：同一选项/模块连续失败 2 次就停手，按 §0.1 路由或换渲染器，
  不要把一轮预算花在 basemap 探针上（§0.2）
- 渲染成功后**自动跑 measure** 写 `build/defects.json`，并生成
  `build/preview/lowres/final.png`（30 dpi）。第一张完整图出来就进入下面的
  “首次闭环”，不要先修饰再看缺陷
- 需要高分辨率目视时再转 PNG：
  ```bash
  pdftoppm -png -r 150 -singlefile build/out.pdf build/out
  ```
- 模块参数不确定时查 PyGMT/GMT 文档（Context7 或 https://docs.generic-mapping-tools.org/latest/），
  不要猜

### 首次闭环（强制，先验后美）

渲染器返回后，**在改任何配色/字号/位置之前**按顺序做完：

1. 看 `build/preview/lowres/final.png`（30 dpi）：版式、配色、出界、空角一眼可见；
   文字/细线看不清是正常的，不要用 30 dpi 判可读性
2. 读 `build/defects.json`：有 FAIL 先修 FAIL，再谈修饰
3. 写 `build/visual_check.md`：`plan.acceptance` 里每个 `visual` 项一行，
   带 id 和 `PASS`/`FAIL` 结论（finalize 会逐条销号）
4. 跑一次 `finalize.py --rerun`，确认交付链已经闭合；之后再进入打磨循环

这一步是防止“80 轮都在调图、最后没有 defects/finalize”的预算事故：
先形成 plan → render → measure → visual → finalize 的完整闭环，再迭代。

**首图时限**：拿到 plan 后的前 ~15 次工具调用内必须跑出第一张完整图（粗样式也算）。
如果 projection 含 `Oa`（斜轴）或 plan 声明了 `layout.panels`，第一选择是
`render_figure.py`：斜轴默认用 GMT 原生 `-Rwest/south/east/north+r` 矩形框，
直接铺满网格并输出 `build/out.pdf`；只有原生框尺寸匹配不了时才回退重采样。
手写/模板只作为失败后的兜底。

**缺件先查 checkpoint**：`checkpoint.py --stage render` 现在会把
“只有 `build/proto/*.pdf`、没有 `build/out.pdf`”直接判 NOT READY，
并提示最新调试 PDF 的路径。

## 阶段四：校验（几何测量）

调用 `gmt_plot-verify`。

```bash
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-verify/scripts/measure.py \
    --manifest build/manifest.json --plan plan.json --out defects.json
```

`manifest.json` 由渲染器写出，记录最终 PDF 路径和每个快照的图层 id；measure 靠它把缺陷归因到具体图层。
手写/模板路线也必须登记 `plan.json`（登记的是路径字符串）。检查项、容差和 FAIL/WARN 的
定义只在 `../gmt_plot-verify/SKILL.md`，本文件不重复。**0 FAIL 才可交付**。

每个模块级缺陷都带 `step`（`steps/NN_<id>.pdf`）和 `diff`（`preview/diff_NN_<id>.png`），
路径相对 `build/`。调整动作固定为：

1. 打开 `defects.json` 里这条缺陷的 `diff` —— 红色就是该模块这一步画上去的东西；
2. 需要看整体演进时打开 `build/preview/contact.png`（所有快照的接触表）；
3. 改 `plan.json` 对应字段，重跑阶段三、四。

**不要靠对 N 张累计 PDF 做心算定位**，也不要把生成脚本当第一修改现场（脚本用于核对参数或用户明确要手改时）。

## 阶段四点一：视觉自检（必做，执行 Agent 自己看图）

measure 只判几何，不判内容。0 FAIL 之后仍必须自己看一眼最终图；案例 00 第三轮
的花纹可辨性、图例紧贴、海域留白等问题，都是在这一步看出来的，measure 并没有报 FAIL。

1. **先看低分辨率总览**：`build/preview/lowres/final.png`（30 dpi，渲染器自动生成）。
   它足够判断整体版式、配色、留白、元素出界；8pt 字在 30 dpi 只有约 3px 高，
   **不要用它判文字可读性**。
2. 需要看细节时再看 `build/preview/step_NN_<id>.png` / `diff_NN_<id>.png`（110 dpi），
   或按 60–80 dpi 裁局部：
   ```bash
   pdftoppm -png -r 150 -singlefile build/out.pdf build/out   # 全文可读
   ```
   需要定位“哪一层画坏了”时，看 `build/preview/contact.png` 和对应的
   `diff_NN_<id>.png`；看不清就裁局部放大。一次只读需要的图，避免把整套快照塞进上下文。
3. 对照 `request.md` / `plan.json` 逐项检查：
   - **内容**：范围、数据、分类和色标范围是否符合需求；
   - **完整性**：标题、图例、色标、比例尺、指北针、插图、多面板是否齐全；
   - **可读性**：图例文字是否压色块、标注是否被遮挡、纹理是否可辨；
   - **版式**：图例是否压住关键数据、留白是否失衡、边框/刻度是否正确；
   - **输出**：页面是否裁边、分辨率是否够、PDF 是否可打开。
4. 把结论写到 `build/visual_check.md`：通过项、问题、证据（图面位置）、建议。
   `plan.acceptance` 中每个 `check.type=="visual"` 的条目必须单独一行，以 id 开头并写
   `PASS`/`通过` 或 `FAIL`/`未通过`（finalize 按 id 销号；漏写或 FAIL 都不能交付）。
   发现问题 → **即使 measure 是 0 FAIL 也进入阶段五**。
5. 这一步不是额外模型调用：执行 Agent 本身就有多模态能力。不要为了“自检”再启动
   一个独立 review Agent；只有用户要求独立复核时才走阶段四点五。

## 阶段四点二：finalize 交付门（必做）

视觉自检写完后跑一次 finalize。它不判美丑，只确认“可复核、可复现”的产物齐全且互相一致。
**第一次 measure 0 FAIL 后就先跑一次**（让 plan/preflight/defects/visual_check 早落盘），
修饰完成后再跑一次作为最终门禁：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/finalize.py --workdir . --rerun
# 若最终图是探索阶段的原型，例如 build/proto3.pdf：
python3 ${CLAUDE_SKILL_DIR}/scripts/finalize.py --workdir . --rerun --promote build/proto3.pdf
```

它检查：`plan.json` 存在且被 manifest 登记；`plan.md` 存在；`preflight.json` 0 FAIL；
`defects.json` 0 FAIL；manifest 有 final 和全部 `steps/`；`build/plot.py` 存在、语法正确、
含 `savefig`（旧名 `gmt_plot.py`/`gmt_plot_hand.py` 仍兼容）；`build/visual_check.md` 非空，
且 `acceptance` 的每个 visual 项都按 id 销号为 PASS；最终 PDF 能打开。结果写到
`build/finalize.json`，退出码 0 才是 READY。

- `--promote PDF` 把选定的原型复制成 `build/out.pdf` 并更新 manifest。**交付文件永远是
  `build/out.pdf`**，不要把 `test.pdf`、`f4_3.pdf` 一类实验名当交付物
- `--rerun` 在临时副本里删掉 plan 链（`plan.json`/`plan.md`/`preflight.json`/
  `defects.json`/`manifest.json`/输出 PDF/`steps/*.pdf`）后重跑生成脚本，要求重新出一份
  非空 PDF。它同时验证「重要原则 7」：交付脚本运行时不得读 plan.json
- 缺 `plan.json`、`plan.md`、`preflight.json` 或 `visual_check.md` 时不要绕过：补做对应阶段

## 阶段四点五（可选）：独立复核

**正常流程不需要。** 主流程已有 4.1 视觉自检；这里只在以下情况使用：

- 用户明确要求“换个模型/独立审一遍/独立复核（终审）”；
- 交付背书、多人协作，需要一份独立于执行上下文的报告；
- 执行 Agent 没有多模态能力（例如纯文本 harness）。

调用 `gmt_plot-compare`：

1. 生成审查包（确定性，不调用模型）：
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-compare/scripts/prepare_review.py \
       --manifest build/manifest.json --plan plan.json \
       --request request.md --defects defects.json --outdir build/review
   ```
   得到 `final.png`、`review_packet.md`、`review_meta.json`。
2. 让多模态 Agent 按 `${CLAUDE_SKILL_DIR}/../gmt_plot-compare/agents/final-review.md`
   看图并写 `build/review/review_model.json`：
   ```
   Agent(description: "GMT 独立复核", subagent_type: "general-purpose",
         prompt: "读取 <compare>/agents/final-review.md 并按其流程执行。
         packet=build/review/review_packet.md, image=build/review/final.png,
         review_json=build/review/review_model.json")
   ```
3. 校验并归一化：
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-compare/scripts/validate_review.py \
       build/review/review_model.json --out build/review/review_findings.json
   ```

复核反馈怎么处理：

- `fail`：优先改，或由用户明确接受；`warn`：视性价比处理；`info`：只记录。
- 有要改的项 → 交给阶段五 polish，按 `dimension` / `plan_path` 转成 plan 修改，
  然后**重跑阶段三、四**；改完仍须 0 FAIL。
- 模型意见与用户需求冲突时，以用户为准，把冲突摆给用户裁决。
- 没有多模态 Agent 时，可跳过并在交付说明写“独立复核未执行”；
  配置了视觉 API 的项目可用 `gmt_plot-compare` 的备选路径，但结论同样只是建议。

**独立复核是建议性旁路，不是硬门**：它不改变 plan.json 的几何契约，也不能把
measure 的 FAIL 说成通过。

## 阶段五：修饰

有 FAIL 或用户提出意见时，调用 `gmt_plot-polish`：改 plan.json（位置、字号、颜色、图层顺序），
重跑阶段三、四，直到 0 FAIL 或用户接受剩余 WARN。每轮先看 `defects.json` 指向的
`preview/diff_NN_<id>.png`，确认改动只影响目标图层。

这是半自动流程：几何与密度由 measure 自动判定；内容与整体观感由阶段四点一的
视觉自检（执行 Agent 自己看图）把关；独立的阶段四点五只是可选的第二意见，
最终取舍仍在用户。

## 重要原则

1. **阶段之间让用户确认**：计划确认后才下载，数据核对后才渲染，校验报告给用户看
2. **保存中间产物**：`plan.json`、`plan.md`、`preflight.json`、`build/out.pdf`（唯一交付 PDF）、
   `build/manifest.json`、`build/plot.py`（所有路线的交付脚本）、`build/steps/`、
   `build/preview/`（含 `lowres/`）、`build/defects.json`、`build/visual_check.md`、
   `build/finalize.json`。跑了独立复核时还有
   `build/review/`（`final.png`、`review_packet.md`、`review_model.json`、`review_findings.json`）。
   不保留 PS——审查读 PDF/PNG
3. **安全性优先**：互联网下载和本地搜索必须获用户同意
4. **文档查询**：不确定模块参数时查文档，而不是猜
5. **错误处理**：PyGMT 异常里有底层 GMT 的 ERROR 行，读它；最多重试 2 次再升级给用户
6. **改 json 不改图**：所有修正优先落在 plan.json 的数值上，让渲染器重画，而不是手工挪元素
7. **plan 是设计与测量记录，不是脚本的运行时配置**：下游技能只读 plan.json；但
   `build/plot.py`、`build/plot.py` 和模板脚本**运行时不得读 plan.json**，
   页面/图框/视角/字号必须抄进脚本自己的 CONFIG，删除 plan 链后仍能独立重跑
   （`finalize.py --rerun` 验证）。这条不变量只在这里定义，其他文档引用本节。
