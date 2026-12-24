---
name: gmt_plot:pipeline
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
但不允许“先把图在 `/tmp` 里试到完美，最后再补 plan”。预算通常会在补文档之前用完。

```text
0–5 次：  plan.json v0 + preflight.py + checkpoint.py --stage plan
6–15 次： 复制模板/骨架 → build/gmt_plot_hand.py → 第一版完整 PDF
          checkpoint.py --stage render
16–25 次：measure.py + 看图 + build/visual_check.md
          finalize.py --rerun（第一次 0 FAIL 就跑，不要留到最后）
50 turns 或预算过半：冻结功能，只修 FAIL/内容错误/不可读文字
```

- 任何只存在于 `/tmp` 的原型，下一次工具调用必须复制进 `build/` 或丢弃。
- 单个审美参数连续试 3 次仍不满意：保留当前版本，把残留写进 `visual_check.md`，继续交付。
- 完整清单见 `references/quickstart.md`；阶段交界处用
  `python3 ${CLAUDE_SKILL_DIR}/scripts/checkpoint.py --workdir . --stage plan|render|verify|delivery`
  自检。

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
只在用户明确要求独立审计时执行。两者都不改变“measure 0 FAIL 才交付”的几何门禁。

> 第一次用这套流程，先读 `references/walkthrough-scs.md`：南海地形图的完整走查，
> 每一步的命令、期望输出、常见 FAIL 与对应改法。

## 环境检查

```bash
conda activate gmt
gmt --version
python3 -c "import pygmt, fitz; print('pygmt', pygmt.__version__, '| pymupdf', fitz.__doc__)"
```

三样缺一不可：GMT ≥6.5（色标 `-H`、`+m` 行为依赖版本）、PyGMT、PyMuPDF（measure.py 读 PDF）。
未安装时：
- GMT：`conda install -c conda-forge gmt`
- PyGMT/PyMuPDF：`conda install -c conda-forge pygmt pymupdf`
- 或参考 https://docs.gmt-china.org/latest/install/

## 阶段一：计划（plan.json + preflight）

调用 `gmt_plot:plan`。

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

调用 `gmt_plot:download`，按 `plan.md` 的数据需求查 `references/datasets.md`：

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

调用 `gmt_plot:plot`。

```bash
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plot/scripts/render_figure.py plan.json --outdir build
```

- PyGMT 是主链路：**不要改用 bash 脚本**（bash 下模块失败仍返回 0，坏图被当成功）
- 渲染器不是“黑盒画图”，而是**代码生成器**：它写出 `build/gmt_plot.py` 并执行该脚本。
  这个脚本是交付物——脱离本工具也能 `python build/gmt_plot.py` 运行，用户手改的就是它
- 页面默认 `media="auto"`：按图框/元素包围盒 + `page_margin_cm` 生成紧凑页面；固定纸张才写
  `A4`/`letter` 并居中。不要再用 A4 当默认，否则 15cm 的图会缩在 A4 左下角
- 生成的 config 里强制 `MAP_FRAME_TYPE="plain"`：GMT 6.7 默认 `fancy`，矩形投影会出棋盘格边框
- 单个图层/参数不支持：先用 `render_figure.py --list-support` 查支持表、`--check` 空跑；
  一次性需求写 plan 里的 `raw` 图层（原样输出、照常快照，但不参与几何测量，preflight R17 WARN）
- 渲染器不覆盖的版式（3D 曲面/柱、drape、多面板 subplot、pattern 纹理）走模板：
  复制 `gmt_plot-plot/references/templates/` 下对应脚本到 `build/gmt_plot_hand.py`，改顶部
  CONFIG；流程同样强制最小 plan（`render_mode` + `map.perspective` 或 `layout.panels`），
  但**模板运行时不再读 plan.json**：CONFIG 里的页面/图框/视角/面板参数必须与 plan 对齐，
  模板照常产出 `manifest.json` / `steps/` / `out.pdf`。不要因为换写法就跳过 measure
- 整张图 plan 表达不了时，复制 `gmt_plot-plot/references/handwritten_skeleton.py` 手写；
  骨架不读 plan.json（它必须能脱离 plan 独立重跑）。把 plan 的 `page_cm`/`frame_cm`/字号
  抄进顶部 CONFIG，manifest 仍登记 plan 路径，measure 照常按 plan 核对
- **不要把 workspace 里的 `render_figure.py` 当业务代码改**：改动不会回流主仓库，也没有测试；
  确需扩展时回主仓库补分支 + measure 检查。bash 版本只在用户明确索要时作为副本产出
- 产物：`build/gmt_plot.py`（**生成脚本，交付**）、`build/out.pdf`、`build/manifest.json`、
  `build/steps/NN_*.pdf`（逐模块快照）、`build/preview/`（接触表 + 单层差分图）、`build/cpt/`
- 需要目视时转一张 PNG：
  ```bash
  pdftoppm -png -r 150 -singlefile build/out.pdf build/out
  ```
- 模块参数不确定时查 PyGMT/GMT 文档（Context7 或 https://docs.generic-mapping-tools.org/latest/），
  不要猜

## 阶段四：校验（几何测量）

调用 `gmt_plot:verify`。

```bash
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-verify/scripts/measure.py \
    --manifest build/manifest.json --plan plan.json --out defects.json
```

`manifest.json` 由渲染器写出，记录最终 PDF 路径和每个快照的图层 id；measure 靠它把缺陷归因到具体图层。
manifest 没有 plan 时 measure 直接退出（旧产物才用 `--allow-no-plan`）：手写/模板路线也必须登记
`plan.json`（登记的是路径字符串，脚本运行时仍不得读取它）。多面板图在 `plan.layout.panels`
声明行列与间距，measure 会核对每个面板，而不是只看第一行。

它把 PDF 当数据来读（PyMuPDF）：文字有 bbox 和字号，矢量图元有路径，位图有位置。
逐项对照 plan：

- **G1/G2** 页面尺寸（固定纸张或 auto 的 `manifest.page_cm`）、主图框尺寸与 plan 的 `frame_cm` 是否一致
- **G3** 色标 bbox 与 plan 推导值（容差 0.20 cm）
- **G4** 图例/比例尺/指北针/插图的锚点角是否落在 plan 的位置
- **G5** 图例高度、比例尺长度（WARN）
- **G6** `relations` 声明的对齐与堆叠间隙（如岩石图例紧贴年代图例上方）；`acceptance` 失败会带 id
- **T1/T2** 字号是否等于 plan、文字之间是否重叠
- **T3** 图例内部：文字是否压住色块、色块是否互压、子元素是否越界、行距是否过挤
- **D1** 文字是否压在高数据密度格上（8×8 网格，仅看数据图层墨迹）

结果分 FAIL（几何不符，必须修）与 WARN（可疑，报给用户）。**0 FAIL 才可交付**。
每个模块级缺陷都带 `step`（`steps/NN_<id>.pdf`）和 `diff`（`preview/diff_NN_<id>.png`），
路径相对 `build/`。调整动作固定为：

1. 打开 `defects.json` 里这条缺陷的 `diff` —— 红色就是该模块这一步画上去的东西；
2. 需要看整体演进时打开 `build/preview/contact.png`（所有快照的接触表）；
3. 改 `plan.json` 对应字段，重跑阶段三、四。

**不要靠对 N 张累计 PDF 做心算定位**，也不要把生成脚本当第一修改现场（脚本用于核对参数或用户明确要手改时）。

## 阶段四点一：视觉自检（必做，执行 Agent 自己看图）

measure 只判几何，不判内容。0 FAIL 之后仍必须自己看一眼最终图；案例 00 第三轮
的花纹可辨性、图例紧贴、海域留白等问题，都是在这一步看出来的，measure 并没有报 FAIL。

1. 转 PNG（阶段三已转过可跳过）：
   ```bash
   pdftoppm -png -r 150 -singlefile build/out.pdf build/out
   ```
2. 用 Read 打开 `build/out.png`；需要定位“哪一层画坏了”时，再看
   `build/preview/contact.png` 和对应的 `diff_NN_<id>.png`；看不清就裁局部放大。
3. 对照 `request.md` / `plan.json` 逐项检查：
   - **内容**：范围、数据、分类和色标范围是否符合需求；
   - **完整性**：标题、图例、色标、比例尺、指北针、插图、多面板是否齐全；
   - **可读性**：图例文字是否压色块、标注是否被遮挡、纹理是否可辨；
   - **版式**：图例是否压住关键数据、留白是否失衡、边框/刻度是否正确；
   - **输出**：页面是否裁边、分辨率是否够、PDF 是否可打开。
4. 把结论写到 `build/visual_check.md`：通过项、问题、证据（图面位置）、建议。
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

它检查：`plan.json` 存在且被 manifest 登记；`preflight.json` 0 FAIL；`defects.json` 0 FAIL；
manifest 有 final 和全部 `steps/`；`build/gmt_plot.py`（或 `gmt_plot_hand.py`）存在、语法正确、
含 `savefig`；`build/visual_check.md` 非空；最终 PDF 能打开。结果写到 `build/finalize.json`，
退出码 0 才是 READY。

- `--promote PDF` 把选定的原型复制成 `build/out.pdf` 并更新 manifest。**交付文件永远是
  `build/out.pdf`**，不要把 `test.pdf`、`f4_3.pdf` 一类实验名当交付物
- `--rerun` 在临时副本里删掉 plan 链（`plan.json`/`plan.md`/`preflight.json`/
  `defects.json`/`manifest.json`/输出 PDF/`steps/*.pdf`）后重跑生成脚本，要求重新出一份
  非空 PDF。手写/模板脚本若在运行时读 plan.json，会在这里被拦下；这与测评器的
  “standalone editable script” 判据一致
- 缺 `preflight.json`、`plan.json` 或 `visual_check.md` 时不要绕过：补做对应阶段

## 阶段四点五（可选）：独立复核

**正常流程不需要。** 主流程已有 4.1 视觉自检；这里只在以下情况使用：

- 用户明确要求“换个模型/独立审一遍/独立复核（终审）”；
- 交付背书、多人协作，需要一份独立于执行上下文的报告；
- 执行 Agent 没有多模态能力（例如纯文本 harness）。

调用 `gmt_plot:compare`：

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
  配置了视觉 API 的项目可用 `gmt_plot:compare` 的备选路径，但结论同样只是建议。

**独立复核是建议性旁路，不是硬门**：它不改变 plan.json 的几何契约，也不能把
measure 的 FAIL 说成通过。

## 阶段五：修饰

有 FAIL 或用户提出意见时，调用 `gmt_plot:polish`：改 plan.json（位置、字号、颜色、图层顺序），
重跑阶段三、四，直到 0 FAIL 或用户接受剩余 WARN。每轮先看 `defects.json` 指向的
`preview/diff_NN_<id>.png`，确认改动只影响目标图层。

这是半自动流程：几何与密度由 measure 自动判定；内容与整体观感由阶段四点一的
视觉自检（执行 Agent 自己看图）把关；独立的阶段四点五只是可选的第二意见，
最终取舍仍在用户。

## 重要原则

1. **阶段之间让用户确认**：计划确认后才下载，数据核对后才渲染，校验报告给用户看
2. **保存中间产物**：`plan.json`、`plan.md`、`preflight.json`、`build/out.pdf`（唯一交付 PDF）、
   `build/manifest.json`、`build/steps/`、`build/preview/`、`defects.json`、`build/visual_check.md`、
   `build/finalize.json`；手写/模板路线还有 `build/gmt_plot_hand.py`。跑了独立复核时还有
   `build/review/`（`final.png`、`review_packet.md`、`review_model.json`、`review_findings.json`）。
   不保留 PS——审查读 PDF/PNG
3. **安全性优先**：互联网下载和本地搜索必须获用户同意
4. **文档查询**：不确定模块参数时查文档，而不是猜
5. **错误处理**：PyGMT 异常里有底层 GMT 的 ERROR 行，读它；最多重试 2 次再升级给用户
6. **改 json 不改图**：所有修正优先落在 plan.json 的数值上，让渲染器重画，而不是手工挪元素
