# 已验证的 plan.json 范例

制定计划时先在这里找同类图件。这些 plan 都跑过 preflight + 渲染 + 测量（0 FAIL），
可以直接抄结构、抄数值关系，改区域和数据即可。

如果还没决定用哪种版式（单图、双图、多图、图中图、3D……），先读
`references/pattern-catalog.md` 的图型索引；它把图型映射到本目录的范例和模板入口。

| 文件 | 演示什么 |
|------|----------|
| `single_map.json` | 最小单图：Mercator 图框 + 海岸线 + 页面级标题 |
| `panels_1x2.json` | 结构化 1×2 双图：`layout.panels` + `subplot` + 面板标签 |
| `inset_map.json` | 图中图：`inset` 元素的固定尺寸、锚点和内层图层 |
| `regional_relief.json` | 栅格地形 + 光照 + 自定义 CPT 区间；色标/带单位比例尺/指北针三种修饰同图 |
| `global_seismicity.json` | 罗宾逊曲线投影、震中散点、框外图例（offset 要减自身高度） |
| `horizontal_colorbar.json` | 横置色标放图框下方：`+h` + 标注翻面，`size_cm` 宽>高 |
| `left_colorbar.json` | 竖置色标放图框左侧：标注默认压图，要靠 `+mal` 翻面 |
| `profile_section.json` | 非地图投影 `X12c/6c` 的剖面线，frame 分 x/y 轴项写标签 |
| `scs_relief.json` | 完整示例：带标题 frame、海岸线/国界/陆地掩膜、框外竖色标 + 框内带单位比例尺 |
| `subplot_title.json` | 结构化 2×2 + 页面级共享标题：`figure.title`/`subtitle`、`gmt_config`，不需要 raw |

不规则多面板、共享色标、XY 多面板、3D、掩膜和纹理不在本目录复制第二份模板；
从 `references/pattern-catalog.md` 转到 `../../../gmt_plot-plot/references/templates/README.md`。

所有范例都是 `figure.media: "auto"`：页面按图框/元素 + `page_margin_cm` 生成，
不是 A4。只有用户明确要求固定纸张时才改成 `"A4"`/`"letter"`（渲染器会居中）。
图上文字用中文时，必须加 `figure.cjk_ready: true` + `figure.cjk_font`，否则 preflight R16 会拒绝。

## 怎么读

- `_demo` 字段：这条 plan 想演示/钉住什么
- 本目录是发布用只读副本；维护者测试从同名案例读取真源并校验同步，不随包分发
- `grid`/`data` 路径只是原始案例的字段示例；发布包不附输入数据，抄的时候必须换成自己的数据

## 位置语义（三条都要记住）

1. `anchor` 是**元素自己的角**，不是图框的角；`offset_cm` 是该角相对图框同名角的位移，y 向上。
2. 元素放图框**外**时，offset 要把元素自身尺寸算进去：
   高 1.0cm 的图例贴在图框下方 0.8cm，`offset_cm = [0, -1.8]`。
3. `size_cm = [宽, 高]`。色标高>宽是竖排，宽>高触发横排。

## 数据从哪来

这些 plan 不附带输入数据。栅格、事件表和剖面数据都必须替换为用户自己的文件；需要远程
数据时优先写 `@earth_relief_05m` 等 GMT 数据集并在本地用 `grdcut` 裁剪。
`subplot_title` 只使用 GMT 自带 GSHHG，不需要额外数据文件；完整的南海数据走查见
`../../../gmt_plot-pipeline/references/walkthrough-scs.md`。
