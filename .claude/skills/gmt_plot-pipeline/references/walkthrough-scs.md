# 走查：中国南海地形图，从需求到 defects.json

一次完整流程的最小示例。命令中的 `${CLAUDE_SKILL_DIR}` 指本技能目录（`.claude/skills/gmt_plot-pipeline/`）。
SKILL.md 正文里该变量由 Claude Code 在加载时替换；本文件是引用文档，若原样显示变量，就按这个目录手动代入绝对路径。
工作目录是一个空的工程目录。

## 0. 需求

> 绘制中国南海及邻区（105°E–122°E，2°N–23°N）地形图：etopo 色标、地形阴影、
> 竖直色标放图框右侧、海岸线与国界、陆地白色掩膜。

## 1. 准备数据

```bash
conda activate gmt
gmt grdcut @earth_relief_05m -R105/122/2/23 -Grelief_scs_05m.grd
pygmt grdinfo relief_scs_05m.grd   # 或用 gmt grdinfo，确认范围与单位
```

## 2. 写 plan.json

照 `../../gmt_plot-plan/references/plan-examples/scs_relief.json` 抄，把 `grid` 换成
`relief_scs_05m.grd`。关键字段：

```jsonc
"map": {"region":[105,122,2,23], "projection":"M14c", "frame_cm":[14.0,17.83],
        "span_km":1846, "color_layers":1, "frame":["af","WSne","+tSouth China Sea and Adjacent Topography"]},
"elements": [
  {"id":"colorbar_elev","type":"colorbar","anchor":"BR","offset_cm":[0.9,0.4],
   "size_cm":[0.3,11.0],"cpt":{"base":"etopo1","range":[-8000,9000,500]},
   "label":"Elevation (m)","frame":"af+lElevation (m)"},
  {"id":"scalebar","type":"scalebar","anchor":"BL","offset_cm":[0.8,0.8],
   "size_cm":[3.4,0.4],"length_km":500,"unit":true}
]
```

> 示例刻意用英文图上标签。GMT 6.7 直接写中文会在 PDF 里乱码；要写中文，
> 先在环境里配好 CJK 字体/编码链，并在 plan 的 `figure` 里声明
> `cjk_ready: true` + `cjk_font`，否则 preflight R16 会 FAIL。

几个数值的来历：

- `frame_cm` 高 17.83 是墨卡托投影下 2–23°N 对应的实际高度（不是 23−2 度）
- 色标长 11.0cm ≈ 图框高的 62%（preflight R1 要求 60–80%）
- 色标 `offset_cm=[0.9,0.4]`：色标**右边缘**在图框右边缘外 0.9cm，
  左边缘净距 = 0.9−0.3 = 0.6cm（R3 要求 ≥0.47）
- 比例尺 500km / 跨度 1846km ≈ 27%（R6 合格区 20–40%）

## 3. preflight

```bash
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plan/scripts/preflight.py plan.json
# -> no issues   (exit 0)
```

常见的 FAIL 与改法：

| 报错 | 改哪里 |
|------|--------|
| R1 色标长边 = 图框高的 39% | 加长 `size_cm[1]` |
| R3 色标净距 0.45 < 0.47 | 加大 `offset_cm` 或减小厚度 |
| R6 比例尺 22% | 换 500km 这类能落在 25–35% 的整数 |

## 4. 渲染

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/closeout.py --workdir . --render-plan plan.json
# -> 内部调 render_figure.py：生成 build/plot.py 并执行 -> build/out.pdf
#    -> measure/inspect/finalize 一次做完
```

`build/plot.py` 就是这次出图的完整 PyGMT 源码，可以直接看、直接改、脱离技能单独运行：

```bash
python3 build/plot.py        # 等价于上面那次渲染，自己写 out.pdf / manifest.json / steps/
```

脚本按 plan 的三段顺序组织（`layers` → `frame` → `elements`），每个元素上方有注释写明
anchor / offset_cm / size_cm 的来源，实验性手改时先
`cp build/plot.py build/proto/plot_<tag>.py`，交付名 `build/plot.py` 只留一版。

`build/steps/` 有 5 版快照：relief → coast → frame → colorbar → scalebar。
跳到 `frame` 那版能看到"只有数据、没有修饰"的样子（D1 的密度网格就是用它算的）。

## 5. 测量

```bash
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-verify/scripts/measure.py \
    --manifest build/manifest.json --plan plan.json --out defects.json
```

期望输出：

```
density: 8x8, threshold 39.0, 12 dense cells of 64
  [ok] colorbar_elev: colorbar delta +0.00, -0.00, +0.00, +0.00 cm
  [ok] scalebar: scalebar anchor Δ 0.00 cm
frame: 14.00 x 17.71 cm
-> 0 FAIL, 0 WARN
```

如果改成把比例尺放到左下角更靠边（`offset_cm=[0.1,0.1]`），会得到
`G4 scalebar 锚点与计划相差 ...` 或 R9 贴框 FAIL —— 这正是 polish 的输入。

## 6. 目视与交付

```bash
python3 -c "import json; d=json.load(open('build/defects.json')); print(d['pdf_probe'], d['log_audit'], d['data_domain'])"
```

先读结构化证据，再看 `build/preview/lowres/final.png`；只有缺陷指向时才看局部裁剪。
到这里机器能保证的只有：图框尺寸对、元素位置对、字号对、文字不重叠、文字不压密集区，
以及数据域/NaN/CPT 饱和告警已经进入 `defects.json`。内容语义和审美仍要人看图判断。

## 7. 迭代

用户提意见（"色标再短一点"、"比例尺挪到右下"）时走 `gmt_plot-polish`：
改 plan 字段 → 重跑 3–5 步 → 对比 `defects.json` 的 FAIL 数。
不要直接改 PDF，也不要回到 bash 脚本里挪位置；确实要手改，就改 `build/plot.py`
（或它的副本），并记录哪些改动没回填到 plan.json。
