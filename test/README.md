# test/ — 技能套件的端到端测试

`cases/` 测的是**测量链本身**（每个 case 必须能失败）；`test/` 测的是**技能面对真实需求时能做到什么**：一份需求 → 一个 plan.json → preflight → 渲染 → 对账，全程调用 `.claude/skills/*/scripts` 里的真脚本，不复制代码。

```bash
conda activate gmt                # 需要 pygmt + pymupdf
python test/run_all.py            # 全部
python test/run_all.py --only regional_relief --verbose
```

| case | 测什么 | 当前结果 |
|---|---|---|
| `global_seismicity` | 罗宾逊曲线图框（没有四条直边）、内置+自定义 CPT、框外图例 | PASS |
| `horizontal_colorbar` | 横置色标放在图框下方（`+h` + `+mal`） | PASS |
| `left_colorbar` | 竖置色标放在图框左侧（`+mal` 翻面） | PASS |
| `regional_relief` | grdimage + 光照 + 自定义 CPT 区间，与色标一致 | PASS |
| `scs_relief` | 带标题的 frame（`+t` 列表写法）、双线图框、真实海岸线数据 | PASS |
| `profile_section` | 非地图投影 `X12c/6c` 的剖面线 | PASS |
| `subplot_4panel` | 结构化多面板：`subplot` + `layout.panels` | PASS：逐面板 shift_origin、独立图框/快照，measure G2 核对面板数/尺寸/间距 |

`scs_relief` 的 plan 与 `GMT_demo/case01_scs/plan.json` 同源（后者引用本地裁剪网格），
用来保证演示案例和回归案例不会各自漂移。

`render: ok` 的 case 还会被多验一步：`run_all.py` 用 `python build/plot.py` **单独执行生成的脚本**
（不经 renderer），要求退出码为 0。这保证交付给用户的脚本确实能脱离技能跑起来。

`check_contract.py` 另外守住十七条契约：

1. 生成脚本必须写 `MAP_FRAME_TYPE='plain'`；
2. `media="auto"` 的 `manifest.page_cm` 必须等于 plan 推导值；
3. 固定 A4 页面下内容居中；
4. 含中文的 plan 必须被 preflight R16 拒绝，声明 `cjk_ready` + `cjk_font` 后才放行；
5. 每个渲染成功的 build 都必须有 `preview/index.json`、`contact.png`、30 dpi 的
   `lowres/contact.png` 与 `lowres/final.png`，且 PNG/差分图数量与 manifest 快照一致；
6. `raw` 图层要原样落进脚本并出 R17 WARN，写文件的 raw 代码要被拒绝；plan 未知键要 WARN、
   `--strict` 下退出 1；
7. 手写骨架是独立交付物：没有 plan.json 也能出图；manifest 只登记 plan 路径字符串，
   补上最小 plan 后 measure 跑完整检查；
8. preflight 把 10.5cm 图例降为 R4 WARN 并放行；未声明关系的重叠仍 R5 FAIL；
   声明 relation 后放行；
9. relation 定位的图例生成 `_stack_position(...)`，measure G6 认可实测间隙；
   故意把 `gap_cm` 改成 3.0 时 G6 FAIL 且缺陷带 acceptance id；
10. 图例 `text_gap_cm` 过小时 T3 能报“文字压色块”；
11. `categorical` 图层能审计 OGR/GMT、输出有色 `> -G` 分段；生成脚本含参数注释；
12. 可选独立复核包是确定性的（PNG + 需求 + plan 摘要 + 缺陷 + JSON 契约），
    `validate_review.py` 会归一化严重度/维度并**按 findings 重算 verdict**，
    缺字段的 JSON 被拒绝；
13. `preflight.py plan.json` 默认写出 `preflight.json`；R20 拒绝空计划、未知
    `render_mode`、缺 `frame_cm`/`perspective` 的手写或模板计划、非法 `layout.panels`；
14. measure 能从四段刻度线拼出面板图框、按 `layout.panels` 核对每个面板与行列间距、
    检出越出页面的图框、对 3D 跳过 G2/D1、识别轴对齐 `qu`；
15. 六个高级模板（3D 曲面/柱、面板、XY 多面板、裁剪栅格、图案）各自渲染 fixture
    并通过 measure；面板模板每个面板一张快照，页面标题使用页面坐标；XY/裁剪模板
    覆盖对数轴、误差棒、置信带、共享轴标题、图例、栅格掩膜和顶部色标；
16. `finalize.py` 对缺 `plan.md`/`preflight.json`、空 `visual_check.md`、
    visual acceptance 未按 id 销号或销号为 FAIL、`manifest.plan=null` 的工作区退出 1；
    优先认 `build/plot.py`；`--promote` 把原型复制成 `build/out.pdf` 并更新 manifest；
    `--rerun` 在删掉 plan 链的干净副本里重跑，独立脚本通过、读 plan 的脚本失败；
17. 结构化计划可以声明 `panel_label`（图框角方框标签）：preflight 不再提示
    “仅手写/模板支持”，脚本生成 `fig.text(position=..., offset=...)`，
    measure G4 用文字角点核对 anchor+offset，偏移改错即 FAIL。

`check_prior.py` 守住设计先验（preflight R21–R23，全部可豁免/WARN）：

- 违规与正常用例：全球/半球/极区/高纬用错投影、声明 `oblique` 却没用 `-JO`、
  `projection_note` 豁免生效、投影字符串解析失败（唯一的 FAIL）、发散色标 `range`
  不跨 0 或中心偏离（spec 的 `note` 可豁免）、对数轴 region 下界 ≤ 0；
- `references/projection-guide.md` 的 13 个“常见区域”推荐投影必须各自通过规则——
  改指南或改规则导致两者不一致时测试失败，保证先验表和 preflight 同步。

`check_docs.py` 守住文档与校验器一致：

- 扫描色标长边比例与厚度，从 preflight 的**实际行为**反推 R1/R2 的接受区间；
- 要求 `gmt_plot-plan/scripts/preflight.py` 的 docstring 和
  `references/layout-guide.md` 写的区间与之相同，并拒绝旧的 `0.65 ~ 0.85` /
  `0.2 ~ 0.4 cm` 残留；
- 要求 layout-guide 记录多面板色标的分母规则（`shared` / 总版面）。

`check_skills.py` 按 Agent Skills 打包规范检查 7 个 SKILL.md：frontmatter 只有允许的键、
`name` 是 kebab-case 且等于目录名的 kebab 形式、description ≤1024 字符、SKILL.md ≤500 行。
目录名保留 `gmt_plot-*`（外部测评器按这个前缀匹配 transcript），frontmatter 用 `gmt-plot-*`
作为可移植别名；Claude Code 以目录名为准，两者不会互相覆盖。

`run_all.py` 最后会自动调用它们。

## 目录约定

```
<case>/request.md   这张图当初要解决什么（给人看，测试不读）
<case>/plan.json    计划，等同 agent 从需求产出的东西
<case>/expect.json  当前插件应当表现成什么样
<case>/prepare.py   可选：生成合成数据（不联网、确定性）
<case>/build/       产物（已 gitignore）
```

`expect.json`：

```json
{"preflight": "ok|fail", "render": "ok|unsupported", "measure_fail": 0,
 "measure_warn_rules": ["D1"], "gap": "可选的缺口说明"}
```

`measure_warn_rules` 是**精确集合**：多出一条 WARN 也算不通过，因为那意味着图变了。

## 范例同步

plan 技能里有一份只读副本 `gmt_plot-plan/references/plan-examples/`（agent 运行时读它）。
真源仍是本目录的 `test/*/plan.json`，`check_examples.py` 比对两者（忽略 `grid`/`data` 与说明字段），
`run_all.py` 结束时会自动跑：

```bash
python3 test/check_examples.py --verbose
```

改了 test 里的 plan，就同步一次（`--write` 从 `_source` 重新生成，保留 `_demo`）：

```bash
python3 test/check_examples.py --write
```

## 预期钉住当前能力

`expect.json` 钉住的是**当前能力边界**，不是“全绿”。能力升级时（例如 subplot 从
`unsupported` 改成 `ok`），旧预期会立刻 FAIL，提醒把预期和说明一起改掉；
`render: unsupported` 仍可用于尚未覆盖的版式。

## 跑测试时会暴露的问题

这套测试不是为了好看，目前已经逼出这些真问题：

1. GMT ≥6.5 会按色标长度**自动缩放字号**（5cm 的尺标 4pt），必须加 `-H` 才能守住 plan 的字号 —— 否则色标注记和地图刻度字号对不上。
2. 曲线投影（Robinson/Mollweide）的图框是一整条路径，不是四条直边；`measure.frame_rect` 需要回退到"最大绘制对象的包围盒"。
3. 色标注记的默认侧面会随放置位置和字号漂移：带 plan 字体 + `-H` 时，竖标默认在右、横标默认在下；放左侧/顶部时要 `+mal` 翻面。
4. `plot` 图层传 `style=""` 会发出空的 `-S`，GMT 静默不画线，但图框照常输出 —— 只有看渲染结果或对账才发现。
5. `frame` 列表里的 `"+t标题"` 不能单独成项：PyGMT 会把列表拆成多次 `-B`，独立修饰项让 GMT 拒绝整条边框
   （`Offending option -BWSne`）。必须并入轴项写成 `"WSne+t标题"`；渲染器已加 `normalize_frame` 兜底。
6. 同时传 `af` 和 `WSne` 会把图框描两遍，两圈线相距约 0.1cm。`frame_rect` 原来只比较"相邻簇"，
   被这对平行线卡住，退化到去找最大的填充多边形（量出 3.68cm 的假图框）；现在改成全组合配对，
   并在近等面积候选里取内圈。
7. GMT 会把图框边按刻度拆成多段（72→188.7、188.7→305.5…），原来的"必须有一条线贯穿全边"判定因此失效；
   改为检查线段并集是否覆盖整条边。
8. GMT 6.7 的 `MAP_FRAME_TYPE` 默认是 `fancy`，矩形投影 + `af` 会出棋盘格边框；生成脚本必须显式写 `plain`。
9. 固定 `PS_MEDIA="A4"` + `crop=False` 会把 15cm 的图缩在 A4 左下角；现在默认 `media="auto"`，按内容+边距生成页面，固定纸张也居中。
10. GMT 不会因为 `FONT_*` 指到中文字体就正确输出中文；内置范例改用英文，中文 plan 由 preflight R16 强制声明 CJK 环境。
11. 渲染器原先只挑认识的键，plan 里多写的字段被静默丢弃；现在 `--check` 打印 `unknown key`，`--strict` 退出 1。
12. 遇到不支持的图层，eval 里的 agent 会直接改 workspace 的技能副本；现在先走 `raw` 图层（原样输出、不测量），反复出现才回主仓库补分支。
13. plan 表达不了的整张图会完全脱离链路（没有 manifest/steps）；`references/handwritten_skeleton.py` + measure 的部分计划模式把交付契约保住。骨架/模板只把 plan 当设计记录，运行时不得读取；`finalize.py --rerun` 用删掉 plan 链的临时副本验证脚本可独立交付。
14. 旧 preflight 把“图例 3–5cm”当硬 FAIL，用户要求 10.5cm 时 agent 只能交 `plan: null`；现在风格规则降为 WARN，只有“画不出来/违反契约”才 FAIL。
15. OGR/GMT 的 `# @D` 属于前一个 `>` 环；按“下一个环的待定属性”解析会整体错位，把巨大的水体外环涂成上一个类别（案例 00 的日本海红块）。`ogr_gmt.py` + 契约测试把归属规则钉死。
16. GMT 图例高度自适应，靠 `offset_cm` 堆叠两个图例永远对不准；`relations` + 运行时 `_stack_position` 改为量完下方 bbox 再放上方，measure G6 复核间隙。
17. 独立复核如果只让模型自由发挥，输出无法进入下一轮；现在 `prepare_review.py` 固定上下文和 JSON schema，`validate_review.py` 归一化严重度/维度并按 findings 重算 verdict，反馈才能被 polish 消费。
18. 案例 00 第三轮显示执行 Agent 本身就会反复读 `out.png`、裁局部放大并据此改图；再启动同模型、同上下文的复核 Agent 属于重复劳动。现在主流程要求必做 `visual_check.md`（Agent 自己看图），独立复核降为可选的 fresh context 旁路。