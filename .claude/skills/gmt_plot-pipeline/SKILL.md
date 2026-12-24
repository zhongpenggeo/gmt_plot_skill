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

## 全流程概览

```
用户需求 → [1.计划 plan.json + preflight] → [2.下载数据]
         → [3.渲染 render_figure.py] → [4.校验 measure.py]
                                          │ 0 FAIL
                                          ├─→ [4.5 终审（可选，多模态模型）]
                                          ↓                        ↑
                                       [5.修饰 polish] ── 反馈 ────┘
```

`4.5 终审` 默认关闭，只有用户明确要求时执行；它输出建议性反馈，不改变
“0 FAIL 才交付”的几何门禁。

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
   紧贴/堆叠的元素写 `relations`，用户要求写 `acceptance`）并渲染 `plan.md`（人读版）
4. **跑 preflight 硬门**：
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/preflight.py plan.json
   ```
   退出码必须为 0。FAIL 只表示“画不出来/用不了/违反已声明契约”；图例 3–5cm、色标厚度、
   字号比例等版式风格只是 WARN，用户明确要求大图例时照写，不要为消 WARN 改需求或交 `plan: null`。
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
  一次性需求写 plan 里的 `raw` 图层（原样输出、照常快照，但不参与几何测量，preflight R17 WARN）；
  整张图 plan 表达不了时，复制 `gmt_plot-plot/references/handwritten_skeleton.py` 手写，
  仍要产出 `manifest.json` / `steps/` / `out.pdf`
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

## 阶段四点五（可选）：模型终审

**默认不跑。** 只有在用户明确说“让模型看一眼”“终审”“检查内容/审美”，
或项目显式开启终审时执行。跑之前阶段四必须是 0 FAIL；终审不替代 measure。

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
   Agent(description: "GMT 终审", subagent_type: "general-purpose",
         prompt: "读取 <compare>/agents/final-review.md 并按其流程执行。
         packet=build/review/review_packet.md, image=build/review/final.png,
         review_json=build/review/review_model.json")
   ```
3. 校验并归一化：
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-compare/scripts/validate_review.py \
       build/review/review_model.json --out build/review/review_findings.json
   ```

终审反馈怎么处理：

- `fail`：优先改，或由用户明确接受；`warn`：视性价比处理；`info`：只记录。
- 有要改的项 → 交给阶段五 polish，按 `dimension` / `plan_path` 转成 plan 修改，
  然后**重跑阶段三、四**；改完仍须 0 FAIL。
- 模型意见与用户需求冲突时，以用户为准，把冲突摆给用户裁决。
- 没有可用的多模态 Agent 时，可跳过并在交付说明写“终审未执行”；
  配置了视觉 API 的项目可用 `gmt_plot:compare` 的备选路径，但结论同样只是建议。

**终审是建议性门，不是硬门**：它不改变 plan.json 的几何契约，也不能把
measure 的 FAIL 说成通过。

## 阶段五：修饰

有 FAIL 或用户提出意见时，调用 `gmt_plot:polish`：改 plan.json（位置、字号、颜色、图层顺序），
重跑阶段三、四，直到 0 FAIL 或用户接受剩余 WARN。每轮先看 `defects.json` 指向的
`preview/diff_NN_<id>.png`，确认改动只影响目标图层。

这是半自动流程：几何与密度由 measure 自动判定；内容是否正确、风格是否合适，
默认由用户看图决定。可选的终审（阶段四点五）会补一层模型审查，但结论是建议，
最终取舍仍在用户。

## 重要原则

1. **阶段之间让用户确认**：计划确认后才下载，数据核对后才渲染，校验报告给用户看
2. **保存中间产物**：`plan.json`、`plan.md`、`build/out.pdf`、`build/manifest.json`、`build/steps/`、`build/preview/`、`defects.json`；
   跑了终审时还有 `build/review/`（`final.png`、`review_packet.md`、`review_model.json`、
   `review_findings.json`）。不保留 PS——审查读 PDF/PNG
3. **安全性优先**：互联网下载和本地搜索必须获用户同意
4. **文档查询**：不确定模块参数时查文档，而不是猜
5. **错误处理**：PyGMT 异常里有底层 GMT 的 ERROR 行，读它；最多重试 2 次再升级给用户
6. **改 json 不改图**：所有修正优先落在 plan.json 的数值上，让渲染器重画，而不是手工挪元素
