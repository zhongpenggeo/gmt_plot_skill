# 实现原理：一份坐标约定，三处各实现一遍

整套流程只有一条硬约束：**布局在 plan.json 里是数字，画出来也必须是可测的数字**。
脚本链围绕这一条分工——preflight 算、render 画、measure 量、finalize 收口、polish 改回去。

```
plan.json
   │  preflight.py     纯算术，不碰 GMT：R1–R27 几何/字号/占用格/页面/中文预检/raw 提示/
   │                   relations/计划契约、投影/CPT/对数轴先验和页面标题配置
   ▼
render_figure.py      生成 build/plot.py 并执行，compact 检查点 + 元素快照
   │                  → build/plot.py + build/steps/NN_<id>.pdf + build/manifest.json
   │                  → preview.py 栅格化：contact.png + diff_NN_<id>.png
   │                    + lowres/final.png（30 dpi，首次版式自检）
   │                  → 立即跑 measure.py → build/defects.json（首次闭环）
   ▼
measure.py            PyMuPDF 读 PDF 结构，按 manifest 逐步差分
   │                  → defects.json（FAIL/WARN + rule + element + step/diff）
   ▼
finalize.py           交付门：plan/preflight/defects/manifest/steps/脚本/visual JSON/out.pdf
   │                  → build/finalize.json；--rerun 在删掉 plan 链的副本里重跑脚本；
   │                    --promote 可把原型收口为 build/out.pdf
   ▼
polish               改 plan 字段 → 重跑上面三步
```

## 1. 坐标约定

`plan.json` 里的元素位置统一写成：

```jsonc
{"id":"cbar", "type":"colorbar", "anchor":"BR",
 "offset_cm":[0.9,0.4], "size_cm":[0.3,11.0]}
```

语义：**元素的 `anchor` 角**落在「图框同名角 + offset_cm」处，y 轴向上，单位 cm。
`preflight.element_bbox`、`render_figure.element_bbox`、`measure.expected_bbox` 是同一套算术的
三份实现（刻意不共享模块：任何一份漂移，测试会立刻在 G3/G4 上炸出来）。
放图框外时 offset 要减元素自身尺寸——这是最容易错的一步（全球震中范例的图例是 `-1.8` 而不是 `-0.8`）。

## 2. 渲染：为什么是测量检查点，而不是每层一张图

`render_figure.py` 的主循环：

```python
for layer in plan["layers"]:
    draw_layer(fig, layer)          # compact: no snapshot per data layer
draw frame; snapshot("frame")
for raw in raw_layers:
    snapshot(raw)                   # G7 needs its own ink bbox
for el in plan["elements"]:
    draw_element(fig, el, ...); snapshot(idx, el["id"], el["type"])
```

- PyGMT 的 `savefig` 是**累积**的：每一版都包含前面所有模块，所以第 k 版减第 k-1 版 =
  第 k 个检查点新增的文本/矢量/位图。这是元素归因的全部机制，不需要标签、不需要局部重绘。
- **compact 是默认值**：只保留最终数据/图框（subplot 为 `layout`）、raw 图层和每个元素。
  元素之间不能跳过普通文字：否则后一个元素的差分会把前面未快照的文字一起算进去。
  数据层不需要单独归因，因为 G2/T2/T4 量最终 PDF，D1 量最后一个 `kind=frame` 检查点。
- **`--steps full` 才恢复旧行为**：标题、每个数据层、每个 subplot 面板、图框、每个元素都存一版。
  99 个检查点不等于 99 倍精度；多数案例只需要 measure 读到 frame 和元素。
- **实测代价**：case08 的 6 次全图累积导出约 297 秒，仅最终 PDF 约 64 秒；把 step PDF 降成
  30 dpi 没有解决全图重复导出。step PDF 保持矢量，30 dpi 只用于最终 PNG 自检。
- 每次 `savefig(..., crop=False)`，并 `pygmt.config(PS_MEDIA=...)`。`crop=True` 会把页面裁到
  内容边界，页面原点变化，绝对 cm 坐标全部失效。
- 页面策略：`figure.media="auto"` 时按图框/元素包围盒 + `page_margin_cm` 算自定义 `PS_MEDIA`；
  固定纸张则居中。开头显式 `fig.shift_origin(...)` 抵消 GMT 默认的一英寸页边距。
- `pygmt.config(MAP_FRAME_TYPE="plain")`：GMT 6.7 默认 `fancy`，矩形投影 + `af` 会画出棋盘格
  边框；这是 eval 案例 04 的直接缺陷。
- **多面板**：`subplot` 图层按 `layout.panels` 的 rows/cols/gap，逐面板
  `fig.shift_origin` 到网格位置，再画该面板的 layer + 自己的 `basemap` 图框。compact 在所有
  面板完成后存一个 `layout`（`kind=frame`）检查点；面板几何由最终 PDF 的 G2 逐框检查。
  `--steps full` 才保留每面板一张快照。
- **3D**：`grdview`/`plot3d` 图层把 `map.perspective`/`zsize` 传给 GMT；页面按
  `frame_cm` 加 zsize 量级的对称留白，auto 页面最后 `savefig(crop=True)` 裁掉空白
  （3D 没有矩形框，measure 跳过 G2/D1，但仍用最终 PDF ink bbox 检查越页/页边距，并把
  视角/遮挡列为 visual coverage）。需要精确居中的 3D 仍走模板的草稿测量路线。
- 生成脚本开头 `os.chdir(BASE)`（plan 所在目录），数据路径写相对路径：既能在任意 cwd
  独立运行，也绕开 GMT 长绝对输入路径 + `-I+d` 的栈溢出崩溃。
- 中文预检：GMT 6.7 不会自动支持中文（只换字体仍乱码）。plan 的图上文字含中文时，必须声明
  `figure.cjk_ready=true` + `figure.cjk_font`，否则 preflight R16 FAIL；内置范例改用英文标签。
- **受控子集**：渲染器只实现 `--list-support` 列出的键，plan 里多写的键会 WARN（`--strict`
  失败）。单个缺口写 `raw` 图层（原样输出、不测量）；整图缺口用
  `../../gmt_plot-plot/references/handwritten_skeleton.py` 或模板，两者都保留
  `manifest.json` + `steps/` + `out.pdf`。
- `manifest.json` 记录 `{plan, final, page_cm, steps_mode, steps:[{index,id,kind,file}]}`，
  measure 只认这个清单；旧 manifest 没有 `steps_mode` 时按 legacy/full 处理。
- **快照的消费端**：渲染完自动调用 `preview.py`，把每个检查点栅格化一次，并以上一版为底生成差分图
  （新增墨迹红色、消失蓝色）。所有快照共用同一个 `PS_MEDIA`，差分不需要配准。
  `build/preview/index.json` 是 steps → PNG 的映射，measure 用它给缺陷附 `diff` 路径；
  接触表由这次栅格化结果缩略生成，不再对每个 step 额外跑第二遍 30 dpi。`lowres/final.png`
  仍是唯一的 30 dpi 视觉自检图。

## 3. 测量：把 PDF 当数据库

`measure.py` 对每一版快照做三件事：

| 提取器 | 得到什么 | 怎么比较 |
|---|---|---|
| `text_items` | 文本 span：`{text, bbox, size}` | 集合差 → 本步新增文字；判字号、重叠、压数据 |
| `drawing_items` | 矢量：`{bbox, items, type}`，"l" 线段分类成水平/垂直 | 集合差 → 本步新增矢量；判锚点角与尺寸 |
| `image_items` | 位图 bbox | 集合差 → 本步新增位图；色标条就是一张渐变位图 |

坐标统一用 `to_frame_cm()` 从 PDF 的「左上原点、y 向下」换到「图框左下原点、y 向上、cm」，
之后所有断言都在同一坐标系里做加减。

`defects.json` 里模块级条目还带 `step` 和 `diff`（相对 `build/`），因此“哪条缺陷 → 哪一层 →
看哪张图”是一条直接链接，不需要对多张累计 PDF 做心算。

## 4. 图框定位（G2 的前置）

图框不是靠找最大的黑框，而是**重建四条边**：

1. 收集所有水平/垂直线段（长度 > 页面宽/高的 8%），按坐标聚类；
2. 所有 x 簇 × y 簇两两组合，检查四条边是否被线段**并集覆盖**（`covered()`）；
3. 曲线投影（Robinson 等）没有直边 → 回退到全页最大绘制对象的包围盒；
4. 多个候选时取面积最大的一档（≥95%），再取其中**最小**的——`af`+`WSne` 会把框描两遍，
   两圈线相距约 0.1cm，外圈是笔宽撑出来的。但别为了躲双线把 `af` 改成 `f`：
   那会把注记一起关掉，G13 会拿最终 PDF 的坐标标签当场抓住（案例 00）。

踩过的坑：GMT 会把每条边按刻度拆成多段，不能要求"一条线贯穿全边"；双线框会让"相邻簇配对"
永远配不到左右两边。这两条也记录在维护者内部回归说明中（不随包分发）。

## 5. 测量契约

G1–G6、T1–T3、D1 的断言、期望值来源、容差与 FAIL/WARN 级别，以及 `defects.json`
的字段和退出码，只在 `../../gmt_plot-verify/references/full-guide.md` 维护；本节不复制一份，避免两处漂移。

测量实现上的两个非显然设计留在这里：

- **为什么用分位数判 D1**：海岸线的墨迹高度偏斜，mean+σ 在正常地图上选不出任何格子，
  所以取 8×8 格计数的 80 分位（下限 5）。
- **为什么 G4 只比一个轴**：`CTRL_SIZE` 声明每个元素哪些边是渲染器显式设定的；
  图例高度、比例尺长度由 GMT 自适应，只能 WARN，否则每次测量都在和 GMT 的排版算法吵架。

## 6. 维护者回归（不随包分发）

- 维护者的必须失败回归会把 plan 的某个字段改掉 0.5cm 再测，**要求必须报出 G4/G3**；
  海岸线/色标案例还会把标语移到密集格上，要求 D1 必须触发。
- 维护者端到端回归用真实需求跑全链路，`expect.json` 精确声明 `preflight` / `render` /
  FAIL 数 / WARN 规则集合（多一条 WARN 也算不通过）。已知缺口写 `render:"unsupported"`，
  补上实现后该用例会立刻 FAIL，提醒更新预期。
- 文档检查从 preflight 的实际行为反推色标长边/厚度边界，与
  `../../gmt_plot-plan/references/layout-guide.md` 里写的区间对比，防止文档与校验器再次漂移。

## 7. 已知局限

- 曲线投影的图框只能取包围盒，G2 是近似值；
- 渲染器不发射 drape/pattern 等高级内容：这些走 `../../gmt_plot-plot/references/templates/`，
  仍要求 plan + preflight + measure + finalize；模板同样使用紧凑 frame/layout + 元素快照；
- D1 只看矢量/文字墨迹，纯栅格底图的"数据密度"无法判断；
- 图例高度、比例尺长度由 GMT 自适应，plan 只能估，因此最多 WARN；
- 内容是否正确（数据、地质含义）不在测量范围内，仍需人看图。
