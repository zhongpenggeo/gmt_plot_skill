<!-- 完整阶段手册（原 SKILL.md 正文）。
路径一律相对本技能根目录（${CLAUDE_SKILL_DIR}），不是相对本文件。 -->


# GMT 绘图计划技能

> **路径约定**：`${CLAUDE_SKILL_DIR}` 由 Claude Code 在加载时替换为本技能目录的绝对路径（即 `.claude/skills/gmt_plot-plan/`）。
> 文中 `scripts/...`、`references/...` 都相对它；`../gmt_plot-*/...` 是相邻技能。
> 若运行环境未做替换，按本文件所在目录手动代入；**不要假设当前工作目录是技能目录**。

你是一个 GMT 地学绘图专家。你的任务是分析用户的绘图需求，制定完整、可执行的绘图方案。

## 工作流程

### 第零步：风格与版式参考图（可选，先建议一次）

若用户还没提供参考图，在需求分析前**主动建议用户提供**一张“风格与版式参考图”
（例如“如果你有希望接近的成品样式/版式，可以给我一张 png/jpg/pdf”）。用户不提供
就继续，不要反复追问，也不要把它变成硬门。

参考图只用于风格与版式：配色/CPT、字体、边框刻度、组件位置与疏密、整体观感。
用户文字中的区域、数据、要素、标注和输出要求优先；不要求复刻参考图中的具体数据内容。

有参考图时，优先直接读取图片提取风格；若已配置视觉模型 API，也可以调用
`scripts/extract_style.py` 生成结构化的 `STYLE.md`：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/extract_style.py <style_image> --output STYLE.md --output-dir <输出目录>
```

**参数说明：**
| 参数 | 默认值 | 说明 |
|------|--------|------|
| `image` | （必填） | 风格参考图件路径（png/jpg/pdf） |
| `--output STYLE.md` | `STYLE.md` | 风格提取报告输出路径 |
| `--output-dir DIR` | `.` | 输出目录 |

脚本行为（可选路径）：
1. 将参考图件发送给视觉模型（使用 `.env` 中的 `VISION_MODEL_NAME` 和 `VISION_API_KEY`；
   `python-dotenv` 是可选依赖，未安装时可直接设置同名环境变量）
2. 视觉模型从以下维度提取风格要素并映射到 GMT 参数：
   - **色标方案**：识别主色系、CPT 类型、关键颜色值，匹配最接近的 GMT 内置 CPT
   - **排版布局**：子图排列、图件宽高比、色标位置
   - **字体风格**：字体族（衬线/无衬线）、相对大小、粗细
   - **边框标注**：边框样式、刻度方向、经纬度标注格式
   - **地图元素**：海岸线样式、比例尺、指北针、图例等
   - **背景地形**：是否使用山体阴影、海洋填充色等
   - **整体美学**：出版级/报告级/演示级风格定位
3. 输出包含 GMT 实现指南的 `STYLE.md` 文件

若用户提供了多张参考图件，逐张提取，生成 `STYLE_1.md`、`STYLE_2.md` 等，或直接
在计划中记录多张图的共同风格。脚本不可用或 API 未配置时，直接看图提取同样有效；
不要在计划阶段因参考图提取失败而停住。

将参考图路径写入 `plan.meta.style_reference`（字符串或列表），把提取出的关键结论
写入 `plan.meta.style_reference_notes`（字符串或列表）。优先把图片保存在工作目录
并记录相对路径，确保最终视觉自检还能找到它。参考图内容作为计划中的风格约束使用，
尤其是色标方案、字体、边框和组件排版。

若用户未提供风格参考图件，跳过此步，直接进入需求分析。

### 第一步：需求分析

仔细阅读用户的绘图需求（可能来自对话输入或某个文件）。分析以下内容：

1. **图件类型**: 用户要绘制什么类型的图？（地形图、震中分布图、重力异常图、剖面图、三维图等）
2. **地理范围**: 需要覆盖哪个区域？（全球、中国、某个省份、某个经纬度范围）
3. **数据类型**: 需要哪些数据？（地形、地震目录、GPS、断层、重力等）
4. **分辨率要求**: 对数据精度有何要求？（高/中/低分辨率）
5. **输出格式**: 需要什么输出格式？（PDF、PNG、JPG 等）以及尺寸大小
6. **标注需求**: 需要哪些标注？（标题、经纬度、比例尺、图例、文本标签等）
7. **风格与版式参考**: 用户是否提供了参考图？路径是否已写入
   `meta.style_reference`？已提取哪些配色、排版、字体和边框要点？
8. **特殊要求**: 有什么特殊要求或约束？（特定投影、特定色标、多子图等）

### 第二步：检索参考（本技能范例优先，网络次之）

制定方案前先找同类图件的**已验证写法**。优先级：

1. **图型/版式路由（首选入口）**：先跑
   `python3 ${CLAUDE_SKILL_DIR}/scripts/route.py --list`，必要时
   `route.py --show <pattern>`。`--show` 输出可直接复制的 `plan_skeleton`、
   `required_fields`、`commands`、`pitfalls` 和建议 `read` 顺序；先抄 skeleton 再读
   `references/pattern-catalog.md`，把
   “单图 / 双图 / 多图 / 图中图 / 投影 / 3D / XY / 掩膜纹理”映射到推荐路线和
   已验证范例。目录只做索引，具体参数仍回下面的领域指南查。`plan.route` 必须记录
   pattern、reference 和 fallbacks；R27 会校验。选定后必须实际 Read
   `route.reference`；声明 fallback 时还要 Read 对应 `fallback.reference`。
2. **领域/案例检索**：先跑 `python3 ${CLAUDE_SKILL_DIR}/scripts/case_search.py
   --query "<关键词>"`，按一级领域、二级图型、`pattern_id` 和 `formats` 过滤。
   `references/case-index.json` 是检索元数据，`references/domain-taxonomy.json`
   是两级领域表；案例可多标签，不要用单一目录树代替。检索无命中时回到
   `route.py` 的 pattern skeleton，不编造案例。
3. **本技能范例**：`references/plan-examples/` 下逐一跑过 preflight + 渲染 + 测量的
   plan.json，覆盖单图、1×2/2×2 多面板、图中图、地形图、全球震中、横/竖色标、
   剖面图、多面板共享标题和南海完整示例。
   先读 `references/plan-examples/README.md` 的索引，挑同类图件抄结构。
4. **字段定义**：`references/plan.example.json`（核心字段结构示例；受控键以 preflight 为准），
   `references/layout-guide.md`（区域/投影/空白区速查与组件位置公式）
5. **先验决策表**（选投影/色标/坐标轴时必看，都是实测过的表）：
   - `references/projection-guide.md`：范围/纬度 → 投影族与具体 `projection` 字符串，
     含常见区域（全球、东亚、中国、南海、青藏、极区、斜向海岭）的已渲染示例
   - `references/cpt-guide.md`：场景 → CPT 名，发散/循环/分类三类色标规则；
     机器可读推荐表见 `references/cpt-catalog.json`
   - `references/xy-axes-guide.md`：频谱/时间序列的对数轴判断、保方差画法、`-JX..l` 语法
6. **文档**：`../gmt_plot-pipeline/references/gmt-resources.md`、`../gmt_plot-download/references/datasets.md`
7. **网络**（上面都覆盖不到时）：搜索博客/教程，抽取其中的绘图脚本。

> 注意：网上能搜到的 GMT 脚本绝大多数是 **Bash** 写法，而本流水线落笔是 PyGMT + plan.json。
> 参考脚本只作**技法参考**（模块组合、参数取值、色标用法），不要直接沿用其 bash 写法或位置字符串；
> 落到 plan.json 时用 `anchor/offset_cm/size_cm` 表达布局，由渲染器换算。

#### 网络搜索策略

1. **WebSearch 搜索**：使用多个搜索词组合，覆盖中文和英文资源

```
# 搜索词模板（根据用户需求替换关键字）
"GMT 绘制 <图件类型> <区域>"
"GMT <模块名> <图件类型> tutorial"
"GMT map <区域> <数据类型> example"
"GMT 脚本 <图件类型>"
"CSDN GMT <图件类型>" 或 "GMT 绘图"
```

2. **筛选标准**：
   - 优先选择包含完整绘图脚本的资源
   - 优先选择与用户需求的绘图类型匹配的资源

3. **获取内容**：对筛选出的 2-3 篇最有价值的博客，使用 WebFetch 获取全文内容

#### 提取和保存

从获取的博客中：

1. **提取关键信息**：
   - 技术要点和注意事项
   - 参数选择和调优经验
   - 常见错误和解决方案
   - 推荐的模块组合和参数配置

2. **抽取绘图脚本**：优先抽取 PyGMT 代码块；只有 Bash 脚本时也抽取，但标记为"仅技法参考"。

**脚本识别规则：**

博客中的 GMT 绘图脚本通常具有以下特征（满足任意一条即应抽取）：
- **PyGMT**：```python 代码块，含 `pygmt.Figure()` / `fig.grdimage(` / `fig.coast(` 等（**优先**）
- 以 `gmt begin` 开头、`gmt end` 结尾的代码块（GMT 现代模式，Bash）
- 包含 `gmt basemap`、`gmt grdimage`、`gmt coast`、`gmt plot` 等 GMT 命令的连续代码段
- 以 `#!/bin/bash` 开头且包含 GMT 模块调用的代码块
- 被包裹在 ```bash 或 ```sh 代码围栏中，且内容以 `gmt` 开头的段落

**抽取方法：**

```bash
# 从 WebFetch 返回的博客内容中识别并保存 GMT 脚本
# 方法：逐段检查博客中的代码块，满足以下条件的即抽取：
#   1. 代码块中有 gmt 命令（gmt begin / gmt basemap / gmt grdimage 等）
#   2. 代码块构成一个完整或半完整的 GMT 绘图流程

# 保存抽取的脚本
# 文件命名：PyGMT 用 reference_plot_<序号>.py，Bash 用 .sh（从 1 开始递增）
cat > reference_plot_1.py << 'EOF'
# ==========================================
# 来源: <博客URL>
# 标题: <博客标题>
# 说明: <脚本用途描述>
# 关键技巧: <值得借鉴的要点，逐条列出>
# 用法: 仅技法参考，不直接运行；布局要落到 plan.json 的 anchor/offset_cm/size_cm
# ==========================================
<从博客中抽取的完整绘图脚本>
EOF
```

**重要规则：**
- **必须完整抽取**：不要删减脚本内容，保留原始脚本中的所有命令、参数和注释
- **一对一保存**：每个独立的绘图脚本保存为一个 `reference_plot_<N>.py`（PyGMT）或 `.sh`（Bash）文件
- **杜绝捏造**：不要自行编写或修改脚本内容，只抽取博客中**实际存在**的代码
- **标注来源**：每个脚本头部用注释清晰标注来源 URL、博客标题和关键技巧
- **多条脚本**：如果一篇博客包含多个绘图示例，分别保存为不同的 `reference_plot_<N>.sh`
- **没有脚本则不保存**：如果博客中不包含实际的 GMT 绘图代码，只记录其技术要点，不生成空的参考脚本文件

#### 输出搜索结果摘要

将搜索结果整理为简要摘要，格式如下：

```
## 网络参考资源

### 资源 1: [博客标题]
- URL: [链接]
- 作者: [作者名]
- 关键内容: [与当前需求相关的内容摘要]
- 参考脚本: reference_plot_1.sh（保存的脚本路径）
- 借鉴要点:
  - [要点 1]
  - [要点 2]

### 资源 2: ...
```

**注意**：如果没有找到合适的中文博客或参考资料，诚实告知用户并说明将基于 GMT 官方文档和自身经验来制定方案。不要捏造不存在的参考资源。

### 第三步：确定输入资源

根据需求分析，列出所有需要的数据资源：

1. **GMT 远程数据**: 查阅 `../gmt_plot-download/references/datasets.md` 第一章，选择合适的数据集和分辨率
2. **中文社区数据**: 查阅 `../gmt_plot-download/references/datasets.md` 第二章，确认可用的中国区数据
3. **用户本地数据**: 用户是否提供了本地数据文件？
4. **互联网数据**: 参考文件未覆盖的数据才需要上网搜索，需用户同意（尽量避免）

请明确列出每个数据项的：
- 名称和来源
- 分辨率/精度
- 获取方式

### 第四步：确定 GMT 模块方案

根据图件类型，选择需要使用的 GMT 模块：

1. 参考 `../gmt_plot-pipeline/references/gmt-resources.md` 中的模块速查表
2. **参考网络搜索结果**：参考第二步中找到的博客中推荐的模块组合和参数配置
3. 对于不熟悉的模块参数，使用 Context7 查询 GMT 源码或 WebSearch/WebFetch 查询官方文档
4. 列出每个模块的用途和在流程中的顺序

### 第五步：确定色标方案

**先查机器目录，再查指南**：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/cpt_lookup.py --query "<数据/图件关键词>" --limit 3
python3 ${CLAUDE_SKILL_DIR}/scripts/cpt_lookup.py --show <cpt_id> --json
```

`references/cpt-catalog.json` 是人工维护、已做 GMT 验证的常用 CPT 注册表；返回的
`plan_spec` 是可直接抄进图层的起点，但 `range` 必须按实际数据改。`references/cpt-guide.md`
解释三条硬规则（发散对称于 0、循环只用于相位、分类不插值）和 `cmap`/`cpt` 写法。

1. 按数据场景先检索推荐 CPT；同一图层的 `cmap` 与色标 `cpt` 必须使用同一 spec
2. 有明确物理量程时写 `{"base": ..., "range": [...]}`，并把推荐 range 当起点而非答案
3. 有风格参考（第零步）时优先匹配 `STYLE.md` 的 CPT 建议
4. 参考第二步博客里的色标用法，但不照抄彩虹系/`jet` 作定量场
5. 自定义色标也写 `{"base": ..., "range": [...]}`，渲染器会落成 CPT 文件

### 第六步：图件内容分析与组件需求判断

先按 `references/layout-guide.md` 第 1 节判断区域类型（大陆型/海洋型/混合型/
局部小区域）和空白区，再按第 2 节决定每个组件是否需要：

- **色标**：有颜色映射图层就需要；纯矢量图不需要
- **图例**：多类别符号/线型时需要
- **比例尺**：区域图需要；全球图不需要
- **指北针**：默认不加；斜轴/极射投影必须，出版级推荐
- **插图**：中国区域图推荐南海诸岛插图；全球图不需要

不确定时先加上，修饰阶段再删。组件优先级：图例 > 插图 > 比例尺 > 指北针
（色标固定在框外，不参与内部竞争）。

### 第七步：组件位置分配

根据第六步的空白区结论，为每个组件定 `anchor`、`offset_cm`、`size_cm`。
**具体区间、尺寸公式和区域速查表只在 `references/layout-guide.md` 第 3–8 节**，
这里只给默认选择：

| 组件 | 默认 anchor | 何时换位置 |
|------|------------|-----------|
| 色标 | `MR` | 宽幅图换 `BC`；右侧有插图换 `ML` |
| 图例 | 空白角（多为 `TR`） | 数据密集角避开，见 guide §4.2 |
| 比例尺 | `BL` | 与图例同角时换 `BR` |
| 指北针 | `TL` 或 `TR` | 不与图例同角 |
| 插图 | `BR` | 中国区域固定右下 |

冲突让步顺序：插图 > 图例 > 比例尺 > 指北针 > 色标（guide §8）。
多面板共享长色标写 `"shared": true`；两个元素必须紧贴时写 `relations`，
不要手算叠加偏移。

### 第八步：输出计划

**先写 `plan.json`，再由它渲染 `plan.md`。** `plan.json` 是唯一的机器可读真源，`plan.md` 只是给人看的视图。字段结构见 `references/plan.example.json`：

- `render_mode`：`structured`（默认，走渲染器）、`handwritten`（手写 PyGMT 脚本）、
  `template`（复制 `../gmt_plot-plot/references/templates/`）。**有 `layout.panels` 或
  斜轴投影（`map.oblique` / `Oa`）时优先 structured**：渲染器已支持多面板、Oa 原生矩形框、
  页面级共享标题（`figure.title`）、每面板色标/图例/指北针/面板标签，以及 `figure.gmt_config`
  的 GMT 参数覆盖；preflight R24 会在你选 template/handwritten 时提醒。**只有渲染器的图层/
  元素表确实没有你要的能力时才手写**，并在 `plan.note` 写明缺哪个字段/元素。后两条
  **仍然必须有 plan**：
  R20 要求合法 `map.frame_cm`（3D 用 `map.perspective`），以及 layers/elements/
  `layout.grid`/`layout.panels`/`acceptance` 至少一项；只有渲染器被绕过，契约不绕过。
  **plan 是设计与测量记录，不是脚本的运行时配置**：手写/模板脚本必须把页面、图框、
  视角/面板参数抄进自己的 CONFIG，删除 plan.json 后仍能独立重跑
- `figure`：`width_cm`、`base_font_pt`、`title_pt`、`panel_label_pt`、`font_sizes`、`media`、`page_margin_cm`、`dpi`、
  `title`/`subtitle`、`title_gap_cm`、`gmt_config`
  - `title`/`subtitle` 是**页面级共享标题**：渲染器把它画在整组面板（或单图框）上方并计入
    `media="auto"` 的页高，多面板、斜轴投影都直接支持，不需要 `raw` 图层或伪投影：
    ```json
    "figure": {"title": "Hawaiian Topo and Geoid", "title_pt": 11.8,
               "subtitle": "oblique Mercator", "title_gap_cm": 0.35}
    ```
  - `gmt_config` 是 `{大写GMT参数: 标量}`，在生成的 `pygmt.config` 里生效；
    斜轴渲染器对 `Oa` 默认 `MAP_ANNOT_OBLIQUE="lon_horizontal"` +
    `MAP_ANNOT_OFFSET_PRIMARY="0.22c"`（防止角上经/纬注记相碰），plan 可覆盖；
    其余如 `MAP_ANNOT_MIN_SPACING`/`FONT_ANNOT_PRIMARY` 按需写。
    不能设置 `PS_MEDIA`（页尺寸由 `media` + `page_margin_cm` 决定，preflight R26 会拦）
  - 手写/模板路线另外写 `page_cm`（页面宽高），模板的 CONFIG 按它对齐；structured 路线不用写，
    页面由 `media` + 图框/元素包围盒决定
  - `font_sizes` 是逐个元素的例外字号白名单（如 `[10, 12]`）。元素自己的 `font_pt`/`font`
    已自动允许；整图统一字号之外的“有意为之”都写进这里，避免 T1 误报
  - `text` 元素的 `font_pt` 是简写：渲染器把它变成 `"<size>p"`（默认字体族）；
    写了 `font` 则 `font` 优先。其它元素的 `font_pt` 只作为 T1 的期望字号
  - `width_cm` 是**设计画幅宽**，只用于 R10 的字号/图宽比和排版推算；实际页面由 `media` 与 `map.frame_cm` 决定
  - `media` 默认 `"auto"`：页面 = 图框/元素包围盒 + 每边 `page_margin_cm`（默认 1.5），
    不要把 `"A4"` 当默认值；只有用户明确要求固定纸张时才写 `"A4"`/`"letter"`，渲染器会把内容居中
  - 图上文字用中文时，必须同时写 `"cjk_ready": true` 和
    `"cjk_font": "STSong-Light--UniGB-UTF8-H"`（`PSL_custom_fonts.txt` 里的注册名，
    不是系统字体族名），否则 preflight R16 直接 FAIL。环境由用户按
    <https://docs.gmt-china.org/latest/chinese/> 自行配置，技能不代配
- `map`：`region`、`projection`、**`frame_cm`（主图框宽高，二维图必须显式声明）**、`span_km`、`oblique`、`color_layers`、`projection_note`
  - 选投影先查 `references/projection-guide.md`（范围/纬度 → 投影族）；`oblique: true` 必须配 `-JO`
  - 斜轴 native 框四角显示区域外数据是正常交付形态；不要写
    `oblique_mode: "resample"` 去把四角裁白——native 能匹配时该值会被忽略，
    只有原生框匹配不了 `frame_cm` 时渲染器才自动回退重采样
  - `projection_note`（可选字符串）用于声明**有意偏离**决策表的理由（期刊惯例、区域官方投影）；
    写了它，preflight R21 的投影提醒不再报（`projection` 解析失败仍 FAIL）
  - 3D 透视视图用 `perspective: [方位角, 仰角]` 代替 `frame_cm`（坐标轴不是矩形，measure 会跳过
    矩形核对）；不要同时把 2D 图框尺寸硬塞给 3D
- `layout`：`grid`（如 4×4）、`blank_cells`（声明为空白的格子）、
  `panels`（多面板：`{"rows": 2, "cols": 2, "gap_cm": 0.3}`，`gap_cm` 可为 `[dx,dy]`）。
  声明 panels 后 measure 会核对面板数量、每个面板尺寸（= `map.frame_cm`）和行列间距
- `elements[]`：每个元素必须有 `id`、`type`、`on`、`anchor`、`offset_cm`、`size_cm`
  （`panel_label` 例外：它按字体自动定框，不写 `size_cm`），并按需给 `cells`
  - `panel_label`：图框角上的方框标签（`{"type": "panel_label", "text": "(a)",
    "anchor": "TL", "offset_cm": [0.3, -0.3]}`）。`anchor` 是图框角，`offset_cm` 让文字角点
    从该角往图框内侧收（顶角 +x/-y，底角 +x/+y）；字号取 `figure.panel_label_pt`（元素上给
    `font` 可覆盖）。measure G4 用文字角点核对 anchor+offset
  - `panel: N`（1-based）表示元素只锚定到第 N 个面板；多面板图里每个面板各有一个色标/图例时必须写，
    否则 measure 会按“最近面板”解释并给 WARN
  - `shared: true` 表示元素按整幅版面（`layout.panels` 的总宽/高）计算锚点，用于跨面板共享的
    长色标；此时 `size_cm` 是共享元素自身尺寸，不是单面板尺寸
- `layers[]`：每个图层给 `id`、`type` 和该类型支持的键；**支持表以
  `render_figure.py --list-support` 为准**，不要凭印象加字段（未知键会 WARN，`--strict` 失败）。
  - 结构化多面板用一条 `subplot` 图层，面板顺序行优先：
    ```json
    {"id": "panels", "type": "subplot", "nrows": 2, "ncols": 2,
     "panels": [{"id": "a", "layer": {"type": "coast", "water": "lightblue"}},
                {"id": "b", "layer": {"type": "coast", "water": "lightblue"}},
                {"id": "c", "layer": {"type": "coast", "water": "lightblue"}},
                {"id": "d", "layer": {"type": "coast", "water": "lightblue"}}]}
    ```
    `nrows/ncols` 必须与 `layout.panels` 一致（以 layout 为准）；每个面板继承
    `map.region/projection`，可在 panel.layer 里覆盖。
  - 3D 用 `grdview`（`grid`、`drape_grid`、`cmap`、`shading`、`surftype`）或
    `plot3d`（`data`、`style`、`fill`、`cmap`）；`perspective`/`zsize` 默认取
    `map.perspective`/`map.zsize`，`zrange` 可把 4 元素 region 补成 6 元素。
  单个图层/参数确实表达不了时，可写一条 `{"type": "raw", "code": "fig.<...>"}`：
  代码原样进入生成脚本、照常快照，但不参与几何测量（preflight R17 WARN）。
  分类多边形（OGR/GMT，如 geo3al）用 `{"type": "categorical", ...}`，见 plot 技能的
  `../gmt_plot-plot/references/categorical-ogr-gmt.md`
- `relations[]`：元素之间的相对位置契约。两个元素需要**紧贴/堆叠**（例如岩石分类图例
  紧贴在年代图例上方）时，写一条关系，而不是用 `offset_cm` 估算：
  ```json
  {"id": "rock_above_age", "a": "legend_rock", "b": "legend_age",
   "type": "stacked", "side": "above", "align": "R", "gap_cm": [0.05, 0.15]}
  ```
  `a` 必须排在 `b` 之后（渲染时先量 `b` 的实际 bbox 再放 `a`）；
  `side` ∈ `above/below/left/right`，`align` ∈ `L/C/R/T/M/B`，
  `gap_cm` 是数字（按 ±`tolerance_cm`）或 `[min,max]`。
  声明了关系的元素对，preflight R5 不再按"未声明重叠"报 FAIL。
- `acceptance[]`：把用户要求逐条写成可测项，供 verify 销号：
  ```json
  {"id": "A1", "text": "岩石图例紧贴在年代图例上方",
   "check": {"type": "relation", "ref": "rock_above_age"}}
  ```
  `check.type` 支持 `relation`（引用 `relations[].id`）和
  `containment`（`{"type": "containment", "elements": ["legend_rock"]}`，检查元素是否在图框内），
  以及 `visual`（几何测量判不了、必须在 `build/visual_check.json` 以 id/PASS/evidence
  逐条销号的内容项，如“视角能看清主体”“纹理可辨”，条目要带 `text`）。
  acceptance 不通过时，measure 的缺陷项会带上对应的 `acceptance` id。

三条容易写错的约定：

1. **`anchor` 是 GMT 两字符对齐码，先垂直后水平**（`MR` = 中右、`TR` = 右上、`BL` = 左下）。
2. **`offset_cm` 正方向是右/上，量的是元素的锚点角到对应图框角的位移**。所以往内侧放用负偏移（`TR` 图例写 `[-0.4, -0.4]`）；放到框外的色标用正的水平偏移。往框外放**带高度的元素**（图例、横置色标）时，偏移必须再减去自身尺寸：图框下方 0.8cm 的图例高 1.0cm，要写 `[0, -1.8]` 而不是 `[0, -0.8]`。拿不准就写完跑 preflight，它会直接告诉你间隙是多少。
3. **`size_cm` 一律是 `[宽, 高]`**，色标也不例外（竖直色标 `[0.3, 10.5]`）。
4. **色标 `cpt` 可以写内置名，也可以写对象** `{"base": "seis", "range": [0, 700, 100]}`。有明确物理量程（深度、震级、高程）时一律写对象，否则色标会按 CPT 自带区间标注，常见结果是 0–1。

图例的 `items[]` 每项是 `{"symbol": "c", "size_cm": 0.25, "fill": "red", "pen": "0.5p", "text": "Epicenter"}`；渲染器把它拼成 GMT legend spec。

写完后渲染成人读版本，并空跑一次渲染器确认每个键都被支持（不执行 GMT）：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/render_plan.py plan.json --output plan.md
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plot/scripts/render_figure.py plan.json --check
```

**不要手改 `plan.md`**：它由 `plan.json` 渲染，是完整确认稿，必须包含方案摘要、
路线/fallback、画布与地图参数、数据与图层、版面与组件、验收项、preflight 状态和
确认段。参数用中文说明 + GMT/PyGMT 名称展示（如 `region=[105,125,3,25]`、
`projection="M14c"`、`fig.grdimage(...)`），**不要把 `plan.json` 原样当作确认消息**。
完整范例见 `references/plan-examples/README.md`，确认流程见
`references/plan-review.md`。需求背景、参考资料、数据来源这类 plan.json 装不下的
说明，写在旁边的 `request.md` 里，不要塞回 plan.json。

### 第九步：preflight 硬门（必做，不通过不许进入 plot）

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/preflight.py plan.json --domain
# 默认写 plan 同目录的 preflight.json；自定义路径用 --json <file>，
# 确实不需要结构化报告才用 --no-json
```

- **acceptance 结构报错时先 `--fix`**：`preflight.py plan.json --fix --domain`
  会把缺 `check.type`、引用不存在 relation/元素、缺 `text` 的验收项就地规范化
  （能保留意图的转成 visual，否则删除），写回 `plan.json` 并留 `plan.json.bak`。
  修结构只跑一次；之后仍 FAIL 的才是真问题，不要手改 acceptance 超过一轮。

- **退出码 0 才允许进入下一阶段**；有 FAIL 就改 `plan.json` 重跑，最多 3 轮；仍有 FAIL 时把冲突项摆给用户裁决（例如"图例放得下就必须缩到 3.5cm，否则会压数据"）。
- **FAIL 只留给"画不出来/用不了/违反已声明契约"**：数值非法、元素越出页面、未声明关系的元素互相重叠、色标缺 label、中文未声明字体、relation 引用不存在或顺序颠倒等。
- **风格偏差一律 WARN**：图例不在 3.0–5.0cm、色标偏粗、字号比例、四角惯例、贴框裕度、比例尺不在 25–35%、CPT 数量等。用户明确要求大图例（例如 10.5cm）时，**不要为了消 WARN 把图例缩回去**，更不要因此放弃计划（手写/模板路线也必须有 plan）；照写，把 WARN 理由写进计划即可。`--strict` 才会把 WARN 升级为退出码 1，正常流程不用。
- WARN 可以带病前进，但要在计划里写明理由。
- **R20 是计划契约**：`render_mode` 必须是 `structured/handwritten/template`；structured 至少要有
  layers 或 elements；handwritten/template 要有合法 `map.frame_cm`（3D 用 `map.perspective`），
  且 layers/elements/`layout.grid`/`layout.panels`/acceptance 至少一项。空计划、只有说明文字的
  计划、未知顶层字段都会在这里暴露；`layout.panels` 的 rows/cols/gap_cm 也在这里校验。
- 规则 R1–R31 的定义与阈值**以脚本 docstring 为准**；`references/layout-guide.md`
  里的同一组区间由维护者文档检查核对（不随包分发），改一边另一边会报错。
  R21–R23 是先验提醒而不是契约：投影与 range 的搭配（`projection-guide.md`）、发散色标对称
  （`cpt-guide.md`）、对数轴下界（`xy-axes-guide.md`）；**有意偏离就在 plan 里写理由**
  （`map.projection_note` 或 CPT spec 的 `note`），不要为了消 WARN 改掉用户要的版式。
- 这一步是"一步画对"里最便宜的闸门：普通规则**毫秒级、不渲染**，能挡掉"色标压框"
  "元素重叠""字号与画幅不协调""relation 写反"；`--domain` 只因读网格头/表格多花少量
  GMT 查询时间，仍远低于一次渲染。

`R31` 是渲染前数据门：本地 `grid/data` 文件必须存在且非空，表格前两列必须是数值坐标；
远程 `@...` 或模板路径会跳过。普通 `preflight.py plan.json` 只做这项零 GMT 依赖检查，
加 `--domain` 再跑 G8 范围/NaN/CPT 饱和审计（依赖 GMT，结果 WARN）。closeout 默认带
`--domain`；只想检查版式、还没下载数据时可用 `--no-data-check` 临时跳过。

### 第十步：完整计划确认

preflight 退出码为 0 后，重新生成包含校验状态的 `plan.md`，并完整展示给用户：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/render_plan.py plan.json --output plan.md
python3 ${CLAUDE_SKILL_DIR}/scripts/plan_review.py show plan.json
```

- 用户看到的是完整 `plan.md`，不是摘要卡片或 JSON。用户回复“同意/确认”后记录：
  `plan_review.py record plan.json --decision confirmed --note "<用户意见>"`。
- 用户提出修改时，Agent 改 `plan.json`，重跑 preflight、重新生成并再次展示完整
  `plan.md`；不要只展示 diff。
- 首次计划必须确认；之后只在 `render_mode`、fallback 的 `kind/target/reference`
  或顶层 raw 图层变化时重新确认。普通范围、字号、偏移、尺寸调整不重复打断。
- 人工测试在确认后加 `preflight.py plan.json --require-review` 作为进入渲染阶段的
  门禁；自动评测默认不加。

## 重要提示

- 输出计划后，把 `plan.json` 和由它渲染的 `plan.md` 保存在当前工作目录；下游技能
  只读 `plan.json`，不解析 markdown。交付脚本的运行时不变量见
  `../gmt_plot-pipeline/SKILL.md`「重要原则」
- **组件排版分析**：必须执行第六、七步，在计划里给出每个组件的 `anchor`、
  `offset_cm`、`size_cm`，而不是笼统写"放在合适位置"；verify 阶段会逐项量这些值
- 如果用户提供的信息不足以制定完整计划，应主动提问澄清
- 投影选择原则：小区域用 UTM 或等距投影，大区域/全球用 Mollweide 或 Robinson，中国区域用 Lambert 等面积投影
- 风格与版式参考图：若用户提供了参考图，先提取并记录到
  `meta.style_reference_notes`，再在色标、字体、排版、边框等处明确落实；优先直接看图，
  `extract_style.py` 只是可选的视觉 API 路径。参考图不覆盖用户文字中的内容与数据要求
- **网络参考资料**：务必先搜索网络上的相关博客和教程，提取有价值的经验并保存参考脚本。参考脚本文件（`reference_plot_*.sh`）要保留在当前工作目录中，供后续 `gmt_plot-plot` 阶段借鉴使用
- 完成计划后，完整展示 `plan.md` 并提示用户直接回复修改意见；不要要求用户编辑 JSON
