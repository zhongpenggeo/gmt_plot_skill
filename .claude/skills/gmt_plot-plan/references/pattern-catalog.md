# 图型与版式目录（先选路线，再读细文档）

这是 plan 阶段的**薄索引**：把常见的“单图 / 双图 / 多图 / 图中图 / 投影 / 3D”
映射到一条推荐路线和一份已验证材料。它不是参数大全；阈值、字段和投影字符串仍以
脚本与各领域指南为唯一真源。

## 怎么用

1. 先查机器可读注册表，再把结果写进 `plan.route`：
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/scripts/route.py --list
   python3 ${CLAUDE_SKILL_DIR}/scripts/route.py --show single_map
   ```
   `pattern-catalog.json` 是脚本的注册表，本文件是人读索引；两者由测试同步。
   选型后至少 Read `route.reference`；若走 fallback，还必须 Read 对应的
   `fallback.reference`。只运行 `route.py --list/--show` 只证明查了索引，不证明读过细文档。
   领域/案例检索另跑 `scripts/case_search.py`；它按一级领域、二级图型和数据格式
   过滤 `case-index.json`，不替代 pattern 路由。
2. 在需求分析里先确定图型，再查下面的「图型索引」。
3. 默认先走 `structured`：从同类 plan 范例复制结构，只改 `region`、数据路径和元素数值。
4. 结构化字段不够用时，读「参数入口」找到该领域的详细指南，不要从旧博客或 Bash 脚本猜。
5. 只有高级版式或单个缺失图层才转模板、`raw` 或手写脚本；转路线后仍要保留
   `plan.json`、`preflight.json`、manifest 和 measure 契约。

**判定捷径**：先跑一次

```bash
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plot/scripts/render_figure.py plan.json --check
```

受控字段以 `--check` / `--list-support` 的输出为准。`--check` 报 `unknown key` 时，
先把字段改回受控写法；确实没有正式分支，再按下面的兜底路线处理。

## 图型索引

| 图型 | 结构化支持情况 | 推荐写法 / 入口 | 已验证范例 | 细化参考 / 兜底 |
|---|---|---|---|---|
| 单图底图、专题点/线 | 支持 | `map` + `layers`，标题用 `figure.title` | `single_map.json` | `references/projection-guide.md`、`references/cpt-guide.md` |
| 震源机制球叠加地图 | 支持 `meca` 图层 | `layers[].type=meca`；象限配色和尺度写进图层 | `single_map.json` 作地图骨架 | `../../gmt_plot-plot/references/pygmt-gotchas.md` |
| 单图 + 色标/比例尺/指北针 | 支持 | `elements` 的 `colorbar`/`scalebar`/`northarrow` | `regional_relief.json` | `references/layout-guide.md` §5–§6 |
| 区域地形、光照、掩膜海岸 | 支持 | `grdimage` + `coast`，CPT 写 `{base, range}` | `regional_relief.json`、`scs_relief.json` | `references/cpt-guide.md`、`../../gmt_plot-plot/references/pygmt-gotchas.md` |
| 全球专题（散点、海岸、曲线图框） | 支持 | `R`/`N`/`W` 等全球投影 + 外置图例 | `global_seismicity.json` | `references/projection-guide.md` §2–§3 |
| 极区 / 半球投影 | 投影串可直接用；无专用 plan 范例 | 从 `single_map.json` 改 `map.projection`，极区优先 `S`/`A`/`E`/`G` | `single_map.json` 的版式骨架 | `references/projection-guide.md` 的极区行；preflight R21 只提醒、不替你选投影 |
| 横置色标（图框下方） | 支持 | `colorbar` 的 `size_cm` 宽>高，位置见范例 | `horizontal_colorbar.json` | `references/layout-guide.md` §2、`references/cpt-guide.md` |
| 竖置色标（图框左侧） | 支持 | `colorbar` 的 `size_cm` 高>宽，`anchor` 用 `ML` | `left_colorbar.json` | `references/layout-guide.md` §2 |
| 剖面 / XY 单图 | 支持 | `projection` 写 `X<w>c/<h>c`，`map.frame` 分轴写标签 | `profile_section.json` | `references/xy-axes-guide.md` |
| 直方图 / 分箱统计 | 支持 `histogram` 图层 | 非地图 `X` 投影；分箱、计数、四边刻度写进 plan | `profile_section.json` 作 XY 骨架 | `references/xy-axes-guide.md`、`references/layout-guide.md` |
| 1×2 / 2×1 双图 | 支持 | `layout.panels` + 一条 `subplot` 图层；面板顺序行优先 | `panels_1x2.json` | `references/layout-guide.md` §4；面板标签见 `references/layout-guide.md` §8 |
| 2×2 / 规则多图 | 支持 | `rows`/`cols`/`gap_cm` 全部写进 `layout.panels` | `subplot_title.json` | `references/layout-guide.md` §4 |
| 共享页面标题 / 副标题 | 支持 | `figure.title`、`figure.subtitle`、`title_gap_cm` | `subplot_title.json` | `../../gmt_plot-pipeline/SKILL.md` 阶段一字段说明 |
| 跨面板共享色标 | 支持 `elements[].shared`；当前无独立 plan 范例 | 多面板时写 `shared: true`；只属于某面板写 `panel: N` | `../../gmt_plot-plot/references/templates/template_panels.py` | `references/layout-guide.md` 的共享色标段；复杂位置直接改模板 `SHARED_COLORBARS` |
| 不规则多面板、每格内容不同 | 模板 | `render_mode: "template"` + `layout.panels` + 单面板 `frame_cm` | `../../gmt_plot-plot/references/templates/template_panels.py` | `../../gmt_plot-plot/references/templates/README.md` |
| 地图 + 测线剖面 / 叠加剖面 | 模板 | `template_panels.py`；地图与 XY 面板各用独立投影和 frame | `../../gmt_plot-plot/references/templates/template_panels.py` | `references/layout-guide.md`、模板 README 的异构面板段 |
| 地图 + 统计侧栏 | 模板 | `template_panels.py`；侧栏按页面绝对坐标排版，不套 GMT 图例 | `../../gmt_plot-plot/references/templates/template_panels.py` | `references/layout-guide.md`、模板 README |
| 图中图 / 定位小图 / 南海诸岛 | 支持 | `elements[]` 的 `inset`，内层 `layers` 写自己的 `region`/`projection` | `inset_map.json` | `references/layout-guide.md` §7 |
| XY 多面板（折线、误差棒、置信带、对数轴） | 模板 | `template_xy_panels.py`，页面和面板用模板 CONFIG 对齐 plan | `../../gmt_plot-plot/references/templates/template_xy_panels.py` | `references/xy-axes-guide.md`、模板 README |
| GPS/GNSS 速度场 | 结构化 `plot` 画箭头/椭圆；复合图例可 `raw` | 先算 heading/azimuth/length；图例缺复合符号时只把图例降为 raw | `single_map.json` 作底图骨架 | `../../gmt_plot-plot/references/pygmt-gotchas.md`、模板 README 的 raw 段 |
| 3D 曲面 / 柱状图 | 基础视角支持结构化 `grdview`/`plot3d`；精细遮挡与版式走模板 | 先读模板 README；结构化用 `map.perspective` | `template_3d_surface.py`、`template_3d_bars.py` | `../../gmt_plot-plot/references/templates/README.md` |
| 3D draped 贴图曲面 | 模板 | `template_3d_surface.py` 的 `DRAPE`；同时限制 GRID/DRAPE 网格规模后再渲染 | `template_3d_surface.py` | `../../gmt_plot-plot/references/templates/README.md` 的 3D 性能段 |
| 栅格掩膜 / 陆地裁剪 / 纹理填充 | 模板 | `template_clipped_image.py`、`template_patterns.py` | 两个同名模板 | `../../gmt_plot-plot/references/templates/README.md` |
| 网格化方法对比 / 海岸掩膜 / grdclip | 模板 | 每面板独立预处理；共享 `layout.panels`，不强行套结构化 subplot | `template_clipped_image.py` 作掩膜骨架 | 模板 README 的预处理段、`../../gmt_plot-plot/references/pygmt-gotchas.md` |
| 斜轴 Mercator、旋转构造带 | 支持结构化 `Oa` / `OA`（含原生 `+r` 和兜底重采样） | `map.oblique: true`，投影字符串从投影指南抄 | `single_map.json` 作平面骨架；斜轴配方见指南 | `references/projection-guide.md` §3、`../../gmt_plot-plot/references/oblique-mercator.md` |
| 分类多边形（OGR/GMT 地质图） | 支持 `categorical` 图层 | `categorical` + `category_field` + CPT；默认原生渲染保留洞拓扑 | 无独立 plan 范例 | `../../gmt_plot-plot/references/full-guide.md` 的分类图层段、`../../gmt_plot-plot/references/categorical-ogr-gmt.md` |

## 参数入口

常用参数不要在这里复制第二份，按问题去读真源：

| 要查什么 | 去哪里 |
|---|---|
| plan 字段是否受支持 | `python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-plot/scripts/render_figure.py --list-support` |
| 规则编号、阈值、FAIL/WARN 边界 | `scripts/preflight.py` 的 docstring；版式区间的文档一致性由维护者测试核对 |
| 图框、页面、面板间距、元素位置公式 | `references/layout-guide.md` |
| 投影族与具体 `projection` 字符串 | `references/projection-guide.md` |
| CPT 场景、发散/循环/分类色标 | `references/cpt-guide.md` |
| XY 轴、对数轴、置信带 | `references/xy-axes-guide.md` |
| 3D、掩膜、纹理、XY 多面板模板 | `../../gmt_plot-plot/references/templates/README.md` |
| 数据源与远程网格 | `../../gmt_plot-download/references/datasets.md` |
| GMT/PyGMT 参数报错 | `../../gmt_plot-pipeline/references/help-lookup.md` 的离线查询阶梯 |

## 兜底路线（按代价从低到高）

1. **结构化**：现有字段能表达时，回到 plan 改数值或换 `raw`/模板；不要先改渲染器。
2. **`raw` 图层**：只缺一个绘制模块或一个参数时使用。`code` 只画数据，不写
   `basemap`/`frame`；它原样进 `build/plot.py`，但没有几何测量。
3. **模板**：整类版式（不规则面板、XY 多面板、掩膜、纹理、复杂 3D）从
   `../../gmt_plot-plot/references/templates/` 复制到 `build/plot.py`，改顶部 CONFIG，
   并保持页面/面板/视角与 plan 对齐。
4. **手写骨架**：只适用于图型无法迁移到 plan 的情况；从
   `../../gmt_plot-plot/references/handwritten_skeleton.py` 起步，仍产出 manifest、
   steps、defects 和 finalize 契约。

不要为了“看起来像”而手写整张图后丢掉 plan；也不要为了消一条 WARN 把用户明确要求的
版式改小。先选对路线，再在 `plan.json` 里把位置和字号钉死。
