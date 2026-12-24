# 分类多边形（OGR/GMT）图层

地质图、土地利用图、构造分区图的常见数据格式是 OGR/GMT：`>` 分段 + 属性行。
这类文件看起来像普通 GMT 多边形，但属性归属规则很容易写错，错一格就会
把整片区域涂成相邻类别的颜色。本页说明格式、审计方法，以及在 plan 里的写法。

## 1. 文件结构

```text
# @VGMT1.0 @GPOLYGON
# @NAREA|PERIMETER|TYPE|GLG|GEN_GLG
# FEATURE_DATA
>
# @D31581396321.161|1523494.938||J|J
121.91 53.35
121.94 53.35
...
>
121.90 53.30
...
```

三条规则必须同时成立：

1. `# @N` 声明列名（`|` 分隔），`# @D` 给出一行属性值，顺序与 `# @N` 一致。
2. **`# @D` 属于它前面最近的那个 `>` 环，而不是下一个 `>`。**
   一个要素可以有多个环（外环 + 洞）：只有第一个环带 `@D`，后续 `>` 环
   继承同一组属性。
3. 属性值可以是空字符串（上面的 `TYPE` 为空），空值不是"缺属性"；
   审计时要分别报告"环没有 `@D`"和"字段为空"。

最典型的错误是把 `@D` 当成"下一个 `>` 的待定属性"：指针晚了一个环，
所有类别整体错位，最后那个巨大的外环（常常是水体）拿到了上一个要素的
类别，于是整片海域被涂成陆地分类色。排查时先看**属性错位**，不要先怀疑 CPT。

## 2. 审计：先确认数据能读对

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/ogr_gmt.py geo3al.gmt \
    --cpt geoage.cpt --field GEN_GLG --json audit.json
```

输出要点：

- `columns`：`@N` 列名；没有 `@N` 时按 OGR/GMT 默认顺序
  `AREA|PERIMETER|TYPE|GLG|GEN_GLG` 取字段。
- `rings` / `features`：环数 / 带 `@D` 的要素数。
- `rings_without_attrs`：完全没有属性可继承的环（真正的结构错误）。
- `rings_with_empty_field`：环有属性，但目标字段为空（数据缺口）。
- `categories` / `unresolved`：各分类计数，以及 CPT 里找不到的分类。
  分类名的大小写、全角/半角、`N` 与 `\N` 都算不同键。

`--alias 数据值=CPT键` 可做 Python 审计时的显式映射（可重复），例如：

```bash
python3 ogr_gmt.py geo3al.gmt --cpt geoage.cpt --field GEN_GLG \
    --alias 'N=\N'
```

`--strict` 让"精确键不在 CPT 中"也返回退出码 1。默认只报告，不阻断；它不改变
GMT 原生渲染的查表结果。只有 `render: preprocess` 才会用 `missing_colour`
（默认灰色）兜底，并在生成脚本里写明兜底了多少个环。

CPT 的格式是 `键 颜色 ; 标签`：

```text
A 255/0/0 ; Alpha
B 0/0/255 ; Beta
B black ; 背景（无分号，不算分类）
F white
N 128/128/128
```

带分号的条目才作为分类；裸 `B`/`F`/`N` 是 GMT 的背景/前景/NaN 设置。
颜色支持 `r/g/b` 和命名色（`black`、`lightgray` 等）。

## 3. plan 写法

```json
{
  "id": "geology",
  "type": "categorical",
  "data": "data/geo3al.gmt",
  "cpt": "data/geoage.cpt",
  "category_field": "GEN_GLG"
}
```

- `data`、`cpt`：相对 plan.json 的路径；生成脚本使用相对路径，移动工作区后仍可重跑。
- `category_field`：默认 `GEN_GLG`；列名存在时按列名定位，否则按默认列序。
- `render`：默认 `"native"`；只有显式写 `"preprocess"` 才走 Python 回退。
- `pen`：可选描边；默认不描边，与参考命令 `-G+z` 一致。
- `cpt_aliases`：Python 回退时数据值 → CPT 键的映射；原生模式不允许出现。
- `missing_colour`：Python 回退时找不到分类的兜底色（RGB 0–255）。
- `strict_categories`：Python 回退时精确键缺失直接报错；原生模式不允许出现。

默认渲染路径会把原始 OGR/GMT 直接交给 `fig.plot`。GMT 原生认识 `@D`、`@H` 和
CPT 分类，这样洞拓扑不会在转换中丢失：

```python
fig.plot(data="geo3al.gmt", cmap="geoage.cpt",
         aspatial="Z=GEN_GLG", fill="+z")
```

渲染器仍会先审计，确认没有环缺 `@D`、目标字段没有空值；审计结果写进生成脚本
注释。原生格式、CPT 前缀匹配和等价 GMT 命令见
`references/ogr-gmt-native.md`。

只有需要 `cpt_aliases`、`missing_colour` 或 `strict_categories` 时，才显式写
`"render": "preprocess"`。回退路径会把每个环写成

```text
> -G255/0/0
x y
x y
```

形式的临时文件（`build/data/<layer_id>_categories.gmt`），然后
`fig.plot(data=..., region=..., projection=...)`。临时文件保留原始环顺序和洞的
继承关系，颜色由 Python 从 CPT 精确查表后写入；生成脚本里会注明输入、CPT、分类数、
未解析数和兜底环数，方便手改。原生模式默认不写 `pen`，需要边界线时再显式给
`pen`。

## 4. 图例与配色

- 分类图例用 `legend` 元素，每个 `items[]` 项对应一个分类：
  `{"symbol": "r", "size_cm": 0.3, "fill": "255/0/0", "pen": "0.2p,black", "text": "Alpha"}`。
  `fill` 直接抄 CPT 的颜色，不要只写 "red" 之类的近似色。
- 两个图例需要上下紧贴时，不要靠 `offset_cm` 硬凑：在 `relations` 里声明
  `{"type": "stacked", "side": "above", "align": "R", "gap_cm": [0.05, 0.15]}`，
  渲染器会在运行时量下方图例的实际 bbox，再放上方图例（见 plan 技能的
  relations/acceptance）。GMT 图例高度是自适应的，计划里的 `size_cm[1]` 只是估算。
- 手写 GMT legend spec 时，`S dx sym size fill pen offset text` 的 `offset`
  是**从符号中心量起**的文本起点。`offset` 小于符号半径，文字就会压在色块上；
  经验值是 `0.15~0.2cm + size/2`。行距由最大符号高度决定，符号 0.3cm、
  行距只有 5pt 时必然重叠。

## 5. 相关文件

- 解析/审计/转换：`scripts/ogr_gmt.py`（无第三方依赖，可单独运行）
- plan 字段支持表：`render_figure.py --list-support`
- 分类图层与图例的契约测试：`test/check_contract.py` 的 `categorical` 项
