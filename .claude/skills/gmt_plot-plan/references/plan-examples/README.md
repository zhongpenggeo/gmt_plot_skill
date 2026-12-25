# 已验证的 plan.json 范例

制定计划时先在这里找同类图件。这些 plan 都跑过 preflight + 渲染 + 测量（0 FAIL），
可以直接抄结构、抄数值关系，改区域和数据即可。

| 文件 | 演示什么 |
|------|----------|
| `regional_relief.json` | 栅格地形 + 光照 + 自定义 CPT 区间；色标/比例尺/指北针三种修饰同图 |
| `global_seismicity.json` | 罗宾逊曲线投影、震中散点、框外图例（offset 要减自身高度） |
| `horizontal_colorbar.json` | 横置色标放图框下方：`+h` + 标注翻面，`size_cm` 宽>高 |
| `left_colorbar.json` | 竖置色标放图框左侧：标注默认压图，要靠 `+mal` 翻面 |
| `profile_section.json` | 非地图投影 `X12c/6c` 的剖面线，frame 分 x/y 轴项写标签 |
| `scs_relief.json` | 完整示例：带标题 frame、海岸线/国界/陆地掩膜、框外竖色标 + 框内比例尺 |
| `subplot_title.json` | 结构化 2×2 + 页面级共享标题：`figure.title`/`subtitle`、`gmt_config`，不需要 raw |

所有范例都是 `figure.media: "auto"`：页面按图框/元素 + `page_margin_cm` 生成，
不是 A4。只有用户明确要求固定纸张时才改成 `"A4"`/`"letter"`（渲染器会居中）。
图上文字用中文时，必须加 `figure.cjk_ready: true` + `figure.cjk_font`，否则 preflight R16 会拒绝。

## 怎么读

- `_demo` 字段：这条 plan 想演示/钉住什么
- `_source` 字段：对应的回归用例（`test/<case>/plan.json`）；**以 test 为准**，
  本目录是与它保持同步的只读副本，由 `test/check_examples.py` 校验一致性
- `grid`/`data` 路径是相对于用例目录的；抄的时候换成自己的数据

## 位置语义（三条都要记住）

1. `anchor` 是**元素自己的角**，不是图框的角；`offset_cm` 是该角相对图框同名角的位移，y 向上。
2. 元素放图框**外**时，offset 要把元素自身尺寸算进去：
   高 1.0cm 的图例贴在图框下方 0.8cm，`offset_cm = [0, -1.8]`。
3. `size_cm = [宽, 高]`。色标高>宽是竖排，宽>高触发横排。

## 数据从哪来

这些 plan 的数据文件不在本目录：

- `regional_relief`：由 `test/regional_relief/prepare.py` 用 `gmt grdmath` 合成
- `global_seismicity` / `horizontal_colorbar` / `left_colorbar` / `profile_section`：
  各用例目录下的小样本
- `scs_relief`：`@earth_relief_05m` 按 region 裁剪（`gmt grdcut`），
  完整走查见 `../../../gmt_plot-pipeline/references/walkthrough-scs.md`
- `subplot_title`：coast 图层用 GMT 自带 GSHHG，不需要额外数据文件