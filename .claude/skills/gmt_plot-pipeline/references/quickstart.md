# 快速走查：先落盘，再探索

这张清单是硬顺序，不是建议。它的目的只有一个：**任何时刻中断，工作区里都已经有一份
可检查的 plan、一个可打开的 PDF、一份可复跑的脚本**。不要先把整张图在 `/tmp` 里试到
完美，再回头补文档；预算通常在补文档之前就用完了。

> 本文件只列分阶段命令。**症状 → 该读哪份参考** 的知识路由和停手/升级条件见
> `../SKILL.md` §0.1、§0.2；遇到投影、色标、图例、多面板问题先查表再动手。

## 0. 开工前（0–5 次工具调用）

```bash
pwd
ls data
head -5 data/<第一个数据文件>
```

同时做三件事：

1. 先跑 `../gmt_plot-plan/scripts/route.py --list`（必要时 `--show <pattern>`），
   直接复制输出里的 `plan_skeleton` 作为 `plan.json` 初版，再按 `pitfalls` 改。
   字段可以粗，但必须包含：
   - `route.pattern` / `route.reference` / `route.fallbacks`（非 structured 路线逐项解释）
   - `render_mode`: `structured` / `handwritten` / `template`
   - `figure.width_cm`（structured）/ `figure.page_cm`（手写、模板）、`figure.base_font_pt`
   - 共享标题写 `figure.title`/`subtitle`（structured 直接支持多面板/斜轴，不需要 raw）
   - `map.region`、`map.projection`、`map.frame_cm`（3D 用 `map.perspective`）
   - `layout.panels`（多面板）
   - `elements`（色标/图例/比例尺/面板标签；多面板元素写 `panel`，跨面板色标写 `shared`）
   - `acceptance`（至少 1 条 `visual`）
2. 跑 preflight，再生成完整确认稿（`plan.md` 是 finalize 的必检产物）：

```bash
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/preflight.py plan.json --domain
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/render_plan.py plan.json --output plan.md
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/plan_review.py show plan.json
```

`show` 会完整展示 `plan.md`：中文说明 + GMT/PyGMT 参数，不是 JSON 摘要。用户回复
“同意/确认”后执行 `plan_review.py record plan.json --decision confirmed --note "<意见>"`；
提出修改时改 `plan.json`、重跑 preflight、重新生成并再次完整展示。人工测试在确认后用
`preflight.py plan.json --require-review` 作为进入渲染的门禁；自动评测不加。

3. 跑一次 checkpoint：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/checkpoint.py --workdir . --stage plan
```

> 探索数据可以继续，但 **plan v0 必须先存在**。后面可以改 plan；不要等图画完再补。

## 1. 第一版图（6–15 次工具调用）

按图型选起点，不要先手算版式。**图型 → 模板的对应表只在
`../../gmt_plot-plot/references/templates/README.md` 维护**；二维地图/剖面/色标/图例直接用
`closeout.py --workdir . --render-plan plan.json`（内部调 `render_figure.py`），
模板都不覆盖时用 `../../gmt_plot-plot/references/handwritten_skeleton.py`。

要求：

- 第一版必须**所有面板都在**，允许丑；先验证页面、面板、色标、标题的位置。
- 任何在 `/tmp` 里的原型，下一次工具调用必须复制进 `build/` 或丢弃。只存在于 `/tmp`
  的成果等于没做。
- 只保留最终数据/图框检查点，再为需要单独测量的元素调用 `snap()`；manifest 的 `steps`
  是 measure 归因的依据。不要为每个普通文字/每行命令导出全图；完整演进用
  `render_figure.py --steps full`。
- 色标用 `H=True` 关掉 GMT 的字号缩放；页面坐标文字先回到页面原点，再用
  `region=[0,W,0,H]` + `projection=f"X{W}c/{H}c"`（两条坑位见
  `../../gmt_plot-plot/references/pygmt-gotchas.md` §1、§3.1）。

```bash
# 结构化图：preflight/渲染/measure/inspect/finalize 一次做完
python3 ${CLAUDE_SKILL_DIR}/scripts/closeout.py --workdir . --render-plan plan.json

# 手写/模板：用包装器捕获 GMT_VERBOSE=d 的 stderr，再统一收尾
python3 ${CLAUDE_SKILL_DIR}/scripts/closeout.py --workdir . --run-script build/plot.py

python3 ${CLAUDE_SKILL_DIR}/scripts/checkpoint.py --workdir . --stage render
```

## 2. 第一次校验（16–25 次工具调用）

```bash
# render_figure.py 已自动生成 defects.json 和 preview/lowres/final.png；
# 单独跑 plot.py 后再补一次：
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-verify/scripts/measure.py \
    --manifest build/manifest.json --plan plan.json --out build/defects.json
```

先读 `build/defects.json` 顶层 `pdf_probe`、`log_audit`、`data_domain` 和
`semantic_audit`：
L2 是渲染期 error，L1/L3 覆盖 GMT/psconvert warning，L4 是实际命令与 plan 不一致，
G8 覆盖本地文件/范围/NaN/CPT 饱和，G9–G13 覆盖投影/色标内容/legend 文字/比例尺命令/坐标注记。
render gate 会直接打印 semantic 项和前几条 FAIL（规则+元素+消息），日常不用另开 JSON；
要完整证据时才下钻 `build/semantic_audit.json`。再跑一次统一检查包：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/visual_inspect.py --workdir . \
    --plan plan.json --manifest build/manifest.json --write-visual-scaffold
```

打开 `build/inspect/summary.md`，先看 30 dpi `overview.png` 判版式/配色/出界；
文字可读性只在缺陷指向时看 90 dpi `crop_<id>.png` 或 110 dpi `diff_NN_<id>.png`。
step PDF 不是日常视觉材料，只有 `defects.json` 指向某步时才打开对应图。
summary 顶部的 `priority` 是处理顺序；contact sheet 只作索引，相同 bbox 的 crop 已去重。
逐项销号（不要手改 JSON）：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/visual_inspect.py --workdir . \
    --approve A1 --evidence "看得见的具体现象（范围/遮挡/压字/配色）"
```

一次一个 id；`--reviewed` 可列出实际打开的文件，默认记该 id 的 crop 和 overview。
工具负责写 PASS、当前 PDF 指纹和 `build/visual_check.md` 摘要；
覆盖盲区项另需存在的 `artifact`（默认最终 PDF）。
然后重跑一次 closeout（内含 finalize `--ensure`）：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/closeout.py --workdir .
```

这一步会同时检查 plan/preflight/defects/visual_check/PDF。**不要把它留到
最后才第一次跑**；第一次 0 FAIL 后就跑，能提前暴露缺件和 plan 竞态。
只有要验证脚本脱离 plan 可复现时，才另外跑
`finalize.py --workdir . --ensure --rerun`。

## 3. 预算护栏

完整的时限、两击规则和升级条件见 `../SKILL.md` §0.2。两条最常用的：

- 50 turns 或预算过半：冻结功能，只修 FAIL、明显的内容错误和不可读文字。
- 单个审美参数（色标位置、标题偏移、掩膜半径）连续试 3 次仍不满意：先保留当前版本，
  在视觉 JSON/MD 的 evidence 里记下残留，继续交付；不要为一个参数耗尽预算。
- 探索/修饰写 `build/proto/`（`--outdir build/proto --script build/proto/plot.py`），
  不要过早留下 `build/out.pdf`：评测器会在会话被预算截断时复制当时的
  `build/out.pdf`，之后的修复不会被补送（见 `../SKILL.md` §0.2.1）。
- 交付前再跑一次 checkpoint + closeout：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/checkpoint.py --workdir . --stage verify
python3 ${CLAUDE_SKILL_DIR}/scripts/closeout.py --workdir .
```

## 4. 最常见的四类返工

| 症状 | 先查 |
|---|---|
| flow 说没有 plan/preflight | 是不是最后一条大命令才写？改成开工 5 次内写 plan |
| 色标文字明显偏小 | 是否用了 `H=True`（原理见 `pygmt-gotchas.md` §3.1） |
| 多面板色标被量到页外/另一个面板 | plan 元素写 `panel: N`；跨面板写 `shared: true` |
| 手写脚本 clean-copy 重跑失败 | 脚本是否读了 `plan.json`；把页面/图框/字号抄进 CONFIG |
| GMT/PyGMT 参数不确定/报错 | 先跑 `scripts/error_lookup.py` 查 `error-playbook.json`；未命中再按 `help-lookup.md` 用 `api_probe.py`/`api_doc.py` 和 `gmt <module> -?`；不要先读源码，也不要跑参数矩阵 |
