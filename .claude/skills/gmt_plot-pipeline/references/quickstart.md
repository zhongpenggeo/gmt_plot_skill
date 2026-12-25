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

1. 写 `plan.json` 初版。字段可以粗，但必须包含：
   - `render_mode`: `structured` / `handwritten` / `template`
   - `figure.width_cm`（structured）/ `figure.page_cm`（手写、模板）、`figure.base_font_pt`
   - 共享标题写 `figure.title`/`subtitle`（structured 直接支持多面板/斜轴，不需要 raw）
   - `map.region`、`map.projection`、`map.frame_cm`（3D 用 `map.perspective`）
   - `layout.panels`（多面板）
   - `elements`（色标/图例/比例尺/面板标签；多面板元素写 `panel`，跨面板色标写 `shared`）
   - `acceptance`（至少 1 条 `visual`）
2. 渲染人读版并跑 preflight（`plan.md` 是 finalize 的必检产物）：

```bash
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/render_plan.py plan.json --output plan.md
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/preflight.py plan.json
```

3. 跑一次 checkpoint：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/checkpoint.py --workdir . --stage plan
```

> 探索数据可以继续，但 **plan v0 必须先存在**。后面可以改 plan；不要等图画完再补。

## 1. 第一版图（6–15 次工具调用）

按图型选起点，不要先手算版式。**图型 → 模板的对应表只在
`../../gmt_plot-plot/references/templates/README.md` 维护**；二维地图/剖面/色标/图例直接用
`render_figure.py plan.json`，模板都不覆盖时用 `references/handwritten_skeleton.py`。

要求：

- 第一版必须**所有面板都在**，允许丑；先验证页面、面板、色标、标题的位置。
- 任何在 `/tmp` 里的原型，下一次工具调用必须复制进 `build/` 或丢弃。只存在于 `/tmp`
  的成果等于没做。
- 每个逻辑层后调用 `snap()`；manifest 的 `steps` 是后面 measure 归因的依据。
- 色标用 `H=True` 关掉 GMT 的字号缩放；页面坐标文字先回到页面原点，再用
  `region=[0,W,0,H]` + `projection=f"X{W}c/{H}c"`（两条坑位见
  `../../gmt_plot-plot/references/pygmt-gotchas.md` §1、§3.1）。

```bash
python build/plot.py     # 或 render_figure.py（它会自动跑 measure + 低分辨率预览）
python3 ${CLAUDE_SKILL_DIR}/scripts/checkpoint.py --workdir . --stage render
```

## 2. 第一次校验（16–25 次工具调用）

```bash
# render_figure.py 已自动生成 defects.json 和 preview/lowres/final.png；
# 单独跑 plot.py 后再补一次：
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-verify/scripts/measure.py \
    --manifest build/manifest.json --plan plan.json --out build/defects.json
```

先看 `build/preview/lowres/final.png`（30 dpi）判版式/配色/出界；
文字可读性再看 110 dpi 的 step/diff 或 60–80 dpi 局部裁剪。
把逐项结论写进 `build/visual_check.md`：每个 visual acceptance 一行、带 id 和
`PASS`/`FAIL`（必做，不是可选）。
然后跑一次 finalize：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/finalize.py --workdir . --rerun
```

这一步会同时检查 plan/preflight/defects/visual_check/PDF/脚本独立重跑。**不要把它留到
最后才第一次跑**；第一次 0 FAIL 后就跑，能提前暴露缺件和 plan 竞态。

## 3. 预算护栏

完整的时限、两击规则和升级条件见 `../SKILL.md` §0.2。两条最常用的：

- 50 turns 或预算过半：冻结功能，只修 FAIL、明显的内容错误和不可读文字。
- 单个审美参数（色标位置、标题偏移、掩膜半径）连续试 3 次仍不满意：先保留当前版本，
  在 `visual_check.md` 记下残留，继续交付；不要为一个参数耗尽预算。
- 探索/修饰写 `build/proto/`（`--outdir build/proto --script build/proto/plot.py`），
  不要过早留下 `build/out.pdf`：评测器会在会话被预算截断时复制当时的
  `build/out.pdf`，之后的修复不会被补送（见 `../SKILL.md` §0.2.1）。
- 交付前再跑一次 checkpoint + finalize：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/checkpoint.py --workdir . --stage verify
python3 ${CLAUDE_SKILL_DIR}/scripts/finalize.py --workdir . --rerun
```

## 4. 最常见的四类返工

| 症状 | 先查 |
|---|---|
| flow 说没有 plan/preflight | 是不是最后一条大命令才写？改成开工 5 次内写 plan |
| 色标文字明显偏小 | 是否用了 `H=True`（原理见 `pygmt-gotchas.md` §3.1） |
| 多面板色标被量到页外/另一个面板 | plan 元素写 `panel: N`；跨面板写 `shared: true` |
| 手写脚本 clean-copy 重跑失败 | 脚本是否读了 `plan.json`；把页面/图框/字号抄进 CONFIG |
| GMT 参数不确定/报错 | 按 `help-lookup.md`：`gmt <module> -?` 落盘后读整节，再查 PyGMT `__doc__`；不要跑参数矩阵 |