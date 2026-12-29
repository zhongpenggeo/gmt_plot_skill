<!-- 完整阶段手册（原 SKILL.md 正文）。
路径一律相对本技能根目录（${CLAUDE_SKILL_DIR}），不是相对本文件。 -->


# GMT 绘图技能

> **路径约定**：`${CLAUDE_SKILL_DIR}` 由 Claude Code 在加载时替换为本技能目录的绝对路径（即 `.claude/skills/gmt_plot-plot/`）。
> `scripts/...`、`references/...` 相对它；`../gmt_plot-*/...` 是相邻技能。
> 若运行环境未做替换，按本文件所在目录手动代入；**不要假设当前工作目录是技能目录**。

你是一个 GMT 绘图脚本编写专家。你的任务是根据绘图计划，渲染出图件并保留可审查的中间产物。

> **先分诊，再写代码**：projection 含 `Oa`（斜轴 Mercator）或 plan 有
> `map.oblique` / `layout.panels` 时，先读 `references/oblique-mercator.md`，
> 并**先跑一次 `closeout.py --render-plan plan.json`**（内部 `render_figure.py`）。渲染器默认用 GMT 原生
> `-R...+r` 矩形框（网格铺满、四角有区域外数据），产出可测量的
> `build/out.pdf`；只有原生框尺寸不匹配时才回退重采样。手写/模板只作为
> 兜底。
> 不要先用 `psbasemap` 连续试探 `-JOa` 参数——那是案例 11 耗尽 80 轮的路径。

## 结构化渲染器：render_figure.py（经 closeout 调用）

常规流程不要直接跑本脚本——走 `gmt_plot-pipeline/scripts/closeout.py
--render-plan plan.json`，它一次完成 preflight、渲染、measure、inspect、finalize。
只有调试、`--check`/`--list-support`、或 `build/proto/` 原型时才直接调用：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/render_figure.py plan.json --outdir build
# 生成 build/plot.py，然后运行这个脚本本身
```

不确定 plan 能表达什么时，先查支持表 / 空跑：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/render_figure.py --list-support
python3 ${CLAUDE_SKILL_DIR}/scripts/render_figure.py plan.json --check [--strict]
```

`--list-support` 打印每种 layer/element 接受的键；`--check` 只生成脚本、不执行 GMT。
plan 里的未知字段会打印 `WARN ... unknown key`（`--strict` 时退出码 1），
**不再静默丢弃**。`unsupported type` 同样在 `--check` 阶段就暴露。
渲染器正式执行前还会自动跑 `scripts/check_script.py`：先做 AST 静态检查
（不存在的 PyGMT API、裸 frame 标题、缺失本地 CPT、`no_clip` 重复转发等），
FAIL 直接停止；需要真实 GMT 语法探针时加 `--smoke`。

**交付物里必须有这个脚本。** 完美的自动出图不存在，用户一定会手改：
`build/plot.py` 是可直接编辑、可脱离本工具单独运行的 PyGMT 源码，
渲染器把「计划 → 代码」机械化，脚本就是唯一的渲染路径（生成后立刻执行它，
不是另有一份等价逻辑）。

- plan.json → **PyGMT**；默认 `--steps compact` 只保留**最终数据/图框检查点、raw 图层和每个 plan 元素**的 `build/steps/NN_<id>.pdf`。累计差分（第 k 步减第 k-1 步）仍能精确归因元素，但不为每个数据层/子图面板/标题重复导出全图；调试完整演进时显式加 `--steps full`
- step PDF 是**测量与缺陷归因**的中间产物，不是视觉审阅材料。先看 `preview/lowres/final.png`（30 dpi）；只有 `defects.json` 给出 `step`/`diff` 时才打开对应 `preview/diff_NN_<id>.png`。`contact.png` 是简短检查点索引，不是必须逐张翻看的动画
- 渲染后**自动跑 measure.py** 写 `build/defects.json`（`--no-measure` 可关）。第一次完整渲染就形成 measure→视觉→finalize 的闭环，不要把测量拖到最后
- `GMT_VERBOSE=d` 的 stderr 全量写入 `build/render.log`；`build/log_audit.json`
  汇总 L1–L4，`build/domain_audit.json` 汇总 G8 数据域/NaN/CPT 饱和检查。
  先读这三份结构化证据，再看低分辨率总览
- 快照强制 `crop=False`：裁边会改变页面原点，测量就失去绝对坐标。唯一例外是 auto 页面的 3D 最终 PDF：它没有矩形框可测，最后按 ink 裁边以免交付一张 40% 空白的图
- 页面由 `figure.media` 决定：`"auto"`（默认）= 图框与元素包围盒 + `page_margin_cm`（默认 1.5）每边；`"A4"`/`"letter"` = 固定纸张但把内容**居中**。渲染器用 `fig.shift_origin` 抵消 GMT 默认的一英寸页边距，页面原点仍是已知的绝对坐标（原理与手写注意点见 `references/pygmt-gotchas.md` §1）
- 必须 `pygmt.config(MAP_FRAME_TYPE="plain")`。GMT 6.7 的默认值是 `fancy`，在 Mercator/线性投影 + `frame=["af","WSne"]` 下会画出黑白棋盘格边框（案例 04 的实测缺陷）
- **所有修饰组件的位置都由 anchor/offset_cm/size_cm 推导，不要手写位置字符串**。
  色标 `-Dx` 精确坐标、`+w` 的 `<length>/<thickness>` 顺序、`-H` 关字号缩放、
  `Position(...plotcoords)`、frame 修饰必须并入轴项、空 `style` 会静默不画——
  这些 GMT 6.7 / PyGMT 0.19 的实测行为逐条记在
  `references/pygmt-gotchas.md` §3–§6，写代码前先读，不要在 SKILL 里另抄一份。
  - 一次 basemap 里传两个 `-B`（如 `af` + `WSne`）可能把图框描两遍，两圈线相距约 0.1cm；measure 会在近等面积候选里取内圈，不要被外圈多出的 0.2cm 吓到
  - **`frame` 里必须留 `a`**：`["f", "WSne"]` 和 `["WSne"]` 一个注记都不画（GMT 6.7 实测；案例 00 因此交了张没有经纬度的图）。要避免双线就保留 `af`、让 measure 取内圈，别把 `a` 删成 `f`；G13 会查最终 PDF 里到底有没有坐标标签
- 目前支持 layer：grdimage / coast / plot / meca / histogram / text / frame / raw / categorical /
  **subplot** / **grdview** / **plot3d**；element：colorbar / legend / scalebar / northarrow /
  inset / text / panel_label（`frame` 元素仍只走手写/模板路线）
- 结构化 `scalebar` 的 `unit: true` 会生成 GMT `-L...+u`，给每个距离刻度加单位；
  `label` 对应 `+l`，不是单位开关。`--list-support` 会同时列出 `unit` 和 `label`。
- `subplot` 图层按 `layout.panels`（rows/cols/gap_cm，行优先）逐面板 `shift_origin`，每个面板
  自己画 layer + frame + 快照；`layout.panels` 同时是 measure G2 校验面板数/尺寸/间距的契约。
  面板内元素写 `panel: N`（1-based，行优先），跨面板色标/图例写 `shared: true`。
- `grdview`/`plot3d` 用 `map.perspective` + `map.zsize`（也可写在图层上），`map.zrange`
  可补 6 元素 region；3D 没有矩形框，measure 跳过 G2/D1，视角/遮挡由视觉自检负责
- **斜轴投影**：`map.projection` 以 `Oa`/`OA` 开头或 `map.oblique=true` 时，
  结构化渲染器默认发 `-Rwest/south/east/north+r` + `Oa`，由 GMT 直接铺满
  矩形框并自动注记经纬度；四角显示名义区域外数据是正确行为。只有原生框
  高度匹配不了 `map.frame_cm` 时才回退到 `mapproject -I` + `grdtrack` +
  `xyz2grd` + `-JX` 重采样，该兜底只支持 `grdimage`/`frame`/`raw`，四角会留白。
  显式 `map.oblique_mode: "resample"` 不能强制裁白：native 能匹配时会被忽略。
  细节见
  `references/oblique-mercator.md`
- **页面级共享标题**写 `figure.title`/`subtitle`（可选 `title_gap_cm`）：渲染器在页面归零后、
  面板之前把它画在整组面板上方，并计入 `media="auto"` 的页高；斜轴/多面板都不需要
  `raw fig.text` 或伪 `X` 投影。`figure.gmt_config` 可覆盖 GMT 参数
  （斜轴默认 `MAP_ANNOT_OBLIQUE="lon_horizontal"` + `MAP_ANNOT_OFFSET_PRIMARY="0.22c"`，
  可用 `MAP_ANNOT_MIN_SPACING` 等微调）；`PS_MEDIA` 不允许覆盖（preflight R26）
- `panel_label` 是图框角上的方框标签（"(a)" 这类）：`anchor` 给图框角，`offset_cm` 往图框内侧收
  （顶角用 `[0.3, -0.3]`），字号取 `figure.panel_label_pt`，默认白底黑框；它不写 `x/y`（不是地图坐标），
  也不需要 `size_cm`（GMT 按字体自动定框）。measure G4 用文字角点核对 anchor+offset（0.25cm）
- **生成脚本是给用户手改的**：每个图层/元素上方都有注释，逐项说明 anchor、offset_cm、
  size_cm、颜色、字号、CPT 等参数的含义和正负方向；不要为了"代码干净"删掉这些注释，
  它们就是修改说明书。`legend` 的每个 item 也会逐行列出 symbol/size/fill/pen/text。
- `legend` 元素若在 plan 的 `relations` 里被声明为某个图例的上/下/左/右侧，渲染器会生成
  `_stack_position(...)`：运行时先量参考图例的实际 bbox 再定位，而不是按 `anchor/offset_cm`
  硬放。GMT 图例高度自适应，堆叠时优先用 relations，不要靠估算 offset 去凑间隙。
- 写完脚本后仍需按下面的规范自查；渲染器只是把"计划 → 代码"这一步机械化，不代替判断

## 为什么是 PyGMT 而不是 Bash

PyGMT 是 libgmt 的 ctypes 封装，**渲染结果与 bash 命令逐元素等价**，但有三点对本流水线是决定性的：

1. **错误会抛出来**：bash 下 `gmt grdimage` 失败只打印 ERROR、脚本继续跑到 `gmt end`，返回码仍是 0，坏图被当成功；PyGMT 直接抛异常，并指出具体模块。
2. **能中途快照**：`fig.savefig()` 可在一张画布上累积调用，天然得到"第 k 步"的 PDF——这是 verify 阶段把缺陷归因到具体图层的唯一可靠手段。
3. **输入结构化**：region/projection/frame 直接是 Python 值，plan.json 可逐字段映射，不会出现字符串拼接错误。

**因此不要为了"兼容性"退回 bash**。只有两种例外：用户明确索要 shell 脚本，或目标机器没有 Python 环境——此时额外产出一份 bash 副本，但主链路仍以 PyGMT 脚本为准。

## 前提条件

1. `plan.json` 已通过 preflight 硬门（退出码 0），`plan.md` 已生成
2. 确认所有需要的数据已经就绪（如未就绪，建议用户先运行 `gmt_plot-download`）
3. 确认环境可用：`conda activate gmt && gs --version && python3 -c "import pygmt; print(pygmt.__version__)"`（本机为 `/home/pengzhong/miniconda3/envs/gmt`，PyGMT 0.19 + GMT 6.7；`gs` 不在 PATH 时 `savefig` 会报 `Cannot execute Ghostscript`，渲染器会在执行前直接拒绝）

## 手改生成的脚本

`build/plot.py` 就是给人改的，按这个顺序操作：

1. **读结构**：文件分 `layers` → `frame` → `elements` 三段；每个图层/元素上方注释写明了
   `anchor / offset_cm / size_cm`、颜色/字号/CPT 等每个参数值的含义，顶部有坐标约定
   （cm、原点在图框左下、y 向上）。改参数前先读这段注释，不需要回去猜 plan。
2. **实验先留副本**：`cp build/plot.py build/proto/plot_<tag>.py`。
   重跑 `render_figure.py` 会覆盖 `build/plot.py`，不会管 `build/proto/`；
   原型不要占用交付名。
3. **直接运行**：`python build/plot.py`。脚本自带 `steps/`、`manifest.json`、`out.pdf`
   的写出逻辑，不依赖渲染器进程。脚本开头 `os.chdir(BASE)` 到 plan 所在目录，
   生成的数据路径因此是**相对路径**（也避开 GMT 长绝对路径崩溃）；在脚本里加数据时
   也写相对于工作区根的路径。
4. **再测偏离并看图**：
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-verify/scripts/measure.py \
       --manifest build/manifest.json --plan plan.json --out defects.json
   python3 ${CLAUDE_SKILL_DIR}/scripts/preview.py --manifest build/manifest.json
   ```
   `defects.json` 的每条模块级缺陷都带 `step` 和 `diff`（相对 `build/`），
   直接打开 `diff_NN_<id>.png` 确认改动是否发生在想改的那一层。
   - 改动是**想要**的 → 把 `plan.json` 同步成新数值，保持"计划=图纸"的契约；
     否则以后每轮测量都会报同一条 FAIL。
   - 只是**试验** → 接受 defects，但在交付说明里写清楚哪些偏差是有意的。
5. 挪元素优先改脚本里的 `Position(refpoint=(x, y))` 或回 plan 改 `offset_cm` 重新生成；
   不要在脚本里手写 `-Dj...+o` 或 `-X/-Y` 累计位移。

原型/实验脚本用 `--script build/proto/<name>.py`，交付名 `build/plot.py` 只保留一版。
复制回 `build/plot.py` 时保留骨架里的 `ROOT` 判定块，不要手写只适用于 proto 的 `OUT.parent.parent`；
脚本不在 outdir 下时 `OUT` 会写成绝对路径。`--final` 控制最终 PDF 文件名。

## 单个图层不支持：raw 图层

只缺一个图层或一个参数时，**不要改 workspace 里的 `render_figure.py`**（那是技能源码副本，
既不会回流，也没有测试），也不要为它手写整张图。在 `layers` 里加一条 raw：

```json
{"id": "beachball", "type": "raw", "note": "component=2 暂无结构化分支",
 "code": "fig.meca(spec={...}, scale='1c+m', component=2)"}
```

- `code` 原样写进 `build/plot.py`，照常 `snap()`；生成脚本仍是唯一渲染路径、仍可手改。
- raw 只画**数据**（海岸线、震源球、剖面……）；图框仍由渲染器按 `map.frame` 统一添加，
  不要在 raw 里再写 `basemap`/frame，否则会描两遍。
- 只允许 `fig.` / `pygmt.` 开头的绘图语句；出现 `import`、`open(`、`savefig`、`os.`、`sys.`
  会被拒绝。
- 它**不参与几何测量**：preflight 出 R17 WARN，G3/G4/G5 不会检查它，交付说明里要写明。
- 同一种 raw 用法反复出现时，回主仓库给渲染器补正式分支和 measure 检查，不要长期停在 raw。

## 分类多边形：categorical 图层

OGR/GMT 文件（`>` 分段 + `# @D` 属性，例如 geo3al）用 `categorical` 图层。
默认由 GMT 原生读取属性和洞，不需要先在 Python 里转换：

```json
{"id": "geology", "type": "categorical", "data": "geo3al.gmt",
 "cpt": "geoage.cpt", "category_field": "GEN_GLG"}
```

生成的是 `fig.plot(data=..., cmap=..., aspatial='Z=GEN_GLG', fill='+z')`，等价于
`gmt plot geo3al.gmt -Cgeoage.cpt -aZ=GEN_GLG -G+z`。默认不描边；要边界线时再给
`pen`。

- `# @D` 属于**它前面**的 `>` 环，后续无属性的 `>` 环继承它（洞）。解析错一位，
  整片区域就会拿到相邻类别的颜色。
- 渲染前先审计，确认数据与 CPT 对得上：
  ```bash
  python3 ${CLAUDE_SKILL_DIR}/scripts/ogr_gmt.py geo3al.gmt \
      --cpt geoage.cpt --field GEN_GLG --json audit.json
  ```
- 需要 `cpt_aliases`、`missing_colour`、`strict_categories` 时，显式写
  `"render": "preprocess"`；只有回退路径才会生成 `> -G r/g/b` 临时分段。
- 原生 OGR/GMT、洞标记、CPT 前缀匹配和抽取子集见
  `${CLAUDE_SKILL_DIR}/references/ogr-gmt-native.md`；完整 plan 字段和图例写法见
  `${CLAUDE_SKILL_DIR}/references/categorical-ogr-gmt.md`。

## 手写代码规范（render_figure.py 不支持时）

整张图 plan 表达不了（复合剖面、多坐标轴、特殊拼版）时，从
`${CLAUDE_SKILL_DIR}/references/handwritten_skeleton.py` 起步，不要从空白文件写：

```bash
cp ${CLAUDE_SKILL_DIR}/references/handwritten_skeleton.py build/plot.py
```

骨架已经写好 `OUT/STEPS`、`snap()`、`manifest.json`、`page_cm`、`steps_mode`、`crop=False` 和
`shift_origin`，你只替换中间绘图段。**流程仍然要求 plan.json**（preflight 校验、
measure 用它做 G2–G6、finalize 检查 manifest 登记），但**骨架运行时不再读取它**：
把 plan 的 `page_cm`、`map.frame_cm`（3D 用 `map.perspective`）、`base_font_pt` 抄进顶部
CONFIG；manifest 只把 plan 路径当来源字符串写入。这样脚本删掉 plan 也能独立重跑，
`finalize.py --rerun` 会用干净副本验证这一点。3D/多面板/drape/图案优先用
`references/templates/` 的现成模板。

### PyGMT 骨架

```python
import pygmt

fig = pygmt.Figure()
pygmt.config(PS_MEDIA="18.8cx20.0c", MAP_FRAME_TYPE="plain",
             FONT_ANNOT_PRIMARY="7p", FONT_LABEL="8p", FONT_TITLE="10p")
# 页面尺寸按“内容 + 2×边距”算；手写时不要直接写 "auto"（GMT 不认识），
# 再用 fig.shift_origin(xshift="1.5c", yshift="1.5c") 把内容移到页边距内。

fig.basemap(region=[70, 140, 15, 55], projection="M15c", frame=["af", "WSen+t标题"])
fig.grdimage("@earth_relief_01m", region=[70, 140, 15, 55], cmap="geo", shading="+d")
fig.coast(region=[70, 140, 15, 55], shorelines="0.5p", borders=["1/0.5p"], water="lightblue")
fig.savefig("build/steps/01_base.pdf", crop=False)

fig.colorbar(cmap="geo", position="x12c/4c+jBL+w0.4c/6c+h", frame=["af+lElevation (m)"], H=True)
fig.savefig("build/steps/02_colorbar.pdf", crop=False)
```

### 编写原则

1. 严格按照 plan.json 中的数值（region、projection、frame_cm、字号、颜色）
2. 每个 `savefig(..., crop=False)` 都是全图累计导出，成本远高于一次普通 GMT 命令。只保留一个最终数据/图框检查点，再为需要单独测量的元素调用 `snap()`；不要按 shell 命令、每一行 GMT 调用或每个普通文字逐张导出
3. 投影与 `-R` 保持一致；`-B` 用列表写（`frame=["af", "WSen", "+t标题"]`）
4. CPT 与数据类型匹配：内置名只适合定名 CPT；有明确数据范围时用 `{"base","range"}` 生成
5. 地形图加 `shading="+d"`（或按 plan 的 `-I` 参数）
6. 调试时加 `verbose="d"`，PyGMT 会把底层 GMT 命令行打印出来，便于比对——
   这是排查"图上没东西"最快的手段
7. **交付 PDF + PNG，不需要 PS**：审查读的是 PDF（measure.py 用 PyMuPDF 解析文字/矢量/位图）。只有期刊或老工具链强制要求时才 `savefig("x.ps")`，不要作为中间产物保留

### 查询 GMT / PyGMT 用法

1. 离线优先跑 `../gmt_plot-pipeline/scripts/api_doc.py pygmt.Figure.<method>`，读取
   `signature` + docstring；不要先打开 `site-packages/pygmt/src/*.py`。
2. GMT 底层选项用 `gmt <module> -?` 落盘后按节读；PyGMT 的关键字参数与 GMT 短选项
   一一对应，`frame` 字符串与 `-B` 完全同语法，`-Dx...` 对应 `position="x..."`。
3. 只有 docstring 缺失且已有实际报错时，才按函数名 grep 源码，并在
   `build/proto/help_notes.md` 记录 docstring 不足的具体原因。
4. 拿不准时用 `verbose="d"` 打出实际命令，与文档和 `build/plot.py` 对照。

### 常用参数参考

| 用途 | PyGMT | 等价 GMT |
|------|-------|----------|
| 投影 | `projection="M15c"` / `"R15c"` / `"Q15c"` | `-JM15c` / `-JR15c` / `-JQ15c` |
| 边框 | `frame=["af", "WSen"]` | `-Baf -BWSen` |
| 标题 | `frame=["+t标题"]` | `-B+t"标题"` |
| 海岸线 | `shorelines="0.5p"` | `-W0.5p` |
| 国界 | `borders=["1/0.5p"]` | `-N1/0.5p` |
| 光照 | `shading="+d"` / `"+nt0.5"` | `-I+d` / `-I+nt0.5` |
| 色标位置 | `position="x12c/4c+jBL+w0.4c/6c"` | `-Dx12c/4c+jBL+w0.4c/6c` |
| 禁止字号自缩放 | `H=True` | `-H` |

## 执行流程

### 1. 渲染

```bash
conda activate gmt
# 常规入口（含 measure/inspect/finalize）：
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-pipeline/scripts/closeout.py --workdir . --render-plan plan.json
# 仅调试/原型：
python3 ${CLAUDE_SKILL_DIR}/scripts/render_figure.py plan.json --outdir build
```

### 2. 检查产物

- `build/out.pdf` 与 `build/manifest.json` 存在且非空
- `build/steps/` 的 PDF 数量 = manifest 条目数；compact 通常是 `1 + raw 图层数 + 元素数`，不是 plan 图层数 + 元素数
- `build/preview/lowres/final.png` 先整体扫一眼（30 dpi 看版式/配色/出界）；
  `build/preview/contact.png` 只是检查点索引；缺陷指向某步时才看 `diff_NN_<id>.png`
- 最终外观仍看 `build/preview/lowres/final.png`（差分图会淡化其他层，不适合整体审美）；
  只有缺陷指向文字/细线时才做局部裁剪放大，不默认整页 150 dpi

### 3. 错误处理

PyGMT 的 traceback 会带出底层 GMT 的 `ERROR` 行：
1. 读 traceback 最后一段，定位是哪个模块、哪个参数
2. 数据范围不符 → `pygmt.grdinfo(file)` / `pygmt.info(file)`
3. `style`、`frame` 等字符串被 GMT 拒绝时，用 `verbose="d"` 看实际发出的命令
4. 修正后重跑；最多 2 次，仍失败则把错误和已排除的原因汇总给用户

### 4. 交给校验

渲染成功不等于画对。必须调用 `gmt_plot-verify`（`measure.py`）对 PDF 做几何测量，
拿到 `defects.json` 后才能进入 polish 或交付。

## 输出格式

```
## 渲染结果

### 输入
- plan.json: [路径]（preflight: 通过）
- 渲染方式: render_figure.py 生成脚本并执行 / 手写 PyGMT（副本）

### 产物
- **生成脚本: build/plot.py（交付物，可独立运行、可手改）**
- 主图件: build/out.pdf（+ build/out.png 预览）
- 清单: build/manifest.json
- 测量检查点: build/steps/（compact，通常 1 + raw + 元素）
- 预览: build/preview/contact.png + diff_NN_<id>.png + lowres/final.png
- 即时测量: build/defects.json（渲染后自动生成）
- 渲染日志: build/render.log；审计: build/log_audit.json + build/domain_audit.json
- 数据准备: build/cpt/, build/data/（如有）

### 使用的图层/元素
- [layer/element id]: [模块] — [用途]
...

### 遇到的问题和解决方案
- [如有问题，记录在此]
```

## 中文文本（CJK）

GMT 6.7 **不会**因为 `FONT_TITLE` 指到中文字体就正确输出中文；PDF 里会变成
`ä¸­...` 这类乱码。完整链路需要注册 `PSL_custom_fonts.txt`、给 Ghostscript 配
`cidfmap`，并设置 `PS_CHAR_ENCODING=Standard+`（见
`../gmt_plot-pipeline/references/gmt-resources.md` 的“中文文本”一节）。

本流水线不自动改用户环境：环境由用户自己或用户指挥的 agent 按
<https://docs.gmt-china.org/latest/chinese/> 配置，技能不代配。preflight 用 R16 把这件事
变成显式契约：

- plan 里出现图上中文（title/label/frame/text）时，必须写
  `"figure": {"cjk_ready": true, "cjk_font": "STSong-Light--UniGB-UTF8-H"}`；
- `cjk_font` 必须是 `PSL_custom_fonts.txt` 里注册的 `*-UniGB-UTF8-H` 名字，不是
  `Noto Sans CJK SC` 这类系统字体族名（GMT 会按空格拆成字体 `Noto` + 颜色 `Sans`）；
- 没有 `cjk_ready` 就 FAIL，提示改英文或先按上面的链接配置环境；
- 内置范例一律用英文标签，避免把乱码图当成功。

`cjk_font` 会被渲染器写进 `FONT_*`；它只负责选字体，不负责装字体/编码链，也不负责
给 psconvert 传 `-I<cidfmap目录>`——这些都属于用户环境。

## 已知缺口与模板路线

`render_figure.py` 已支持结构化 subplot 和 `grdview`/`plot3d`；仍不发射栅格掩膜、
图案纹理、裁剪图、XY 面板这几类版式。**模板清单、每个模板对应的需求与 plan 字段只在
`references/templates/README.md` 维护**；本文件不重复列表。

复制对应模板到 `build/plot.py`，改顶部 CONFIG。流程仍要求
`plan.json`（`render_mode: "template"`），模板产出相同的 `steps/`、`manifest.json`、
`out.pdf`，measure/finalize 照常工作。多面板必须在 plan 里写 `layout.panels` 和
单面板 `map.frame_cm`；3D 用 `map.perspective`。共享色标写 `shared: true`，只属于
某个面板的色标/图例写 `panel: N`。模板运行时是否读 plan、如何保证独立重跑，见
`../gmt_plot-pipeline/SKILL.md`「重要原则」。

模板之外的实测坑位（页面原点、色标字号/bbox、图例 spec、掩膜、描边地名、
斜 Mercator）见：

- `references/pygmt-gotchas.md`
- `references/oblique-mercator.md`
- `references/outlined-labels.md`

**选什么**（投影/CPT/坐标轴）不是本技能的职责，先看 plan 技能的实测决策表：
`../gmt_plot-plan/references/projection-guide.md`、`cpt-guide.md`、`xy-axes-guide.md`。

- 只有单项参数缺失时，优先用 plan 的 `raw` 图层补那一块，仍保留快照。
- `element.type == "symbol"` 尚未实现；需要时手写 `fig.plot(style="c...")` 并保留对应快照。
- 不要停在“无法渲染”：要么走模板，要么用手写骨架；两条路都要求最小 plan。
