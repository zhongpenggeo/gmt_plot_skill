# OGR/GMT 原生渲染

OGR/GMT 是 GMT 自己认识的矢量格式。`categorical` 图层默认应把它直接交给
GMT/PyGMT，由 GMT 读取 `@D` 属性、洞标记和 CPT 分类；不要在 Python 里把每个
环改写成 `> -G` 分段，除非确实需要 Python 预处理。

## 1. 原生写法

```python
fig.plot(
    data="geo3al.gmt",
    cmap="geoage.cpt",
    aspatial="Z=GEN_GLG",
    fill="+z",
    region=[70, 150, 13, 55],
    projection="M22c",
)
```

等价 GMT 命令：

```bash
gmt plot geo3al.gmt -R70/150/13/55 -JM22c \
    -Cgeoage.cpt -aZ="GEN_GLG" -G+z
```

- `aspatial="Z=GEN_GLG"` 告诉 GMT：从 `# @N` 声明的属性列里取 `GEN_GLG`，
  作为 CPT 查表的分类值。它对应 `-aZ=GEN_GLG`。
- `fill="+z"` 让 GMT 按 `Z` 值查 `cmap`。它对应 `-G+z`，不是普通单色填充。
- 不写 `pen` 时没有多边形描边；需求要边界线时再显式给 `pen`。这与参考命令一致。
- `data` 和 `cmap` 用普通文件路径即可。生成脚本会先 `chdir` 到 plan 目录，所以
  相对路径可以直接重跑。

## 2. 文件结构与洞

典型头部和环：

```text
# @VGMT1.0 @GPOLYGON
# @R70/150/13/55
# @NAREA|PERIMETER|TYPE|GLG|GEN_GLG
# @Tdouble|double|string|string|string
# FEATURE_DATA
>
# @D123.4|56.7||J|J
...
>
# @H
...
```

- `# @VGMT1.0 @GPOLYGON`、`# @N`、`# @T`、`# FEATURE_DATA` 是 GMT 识别属性列和
  字段类型的依据。自己裁剪数据时不要只保留 `>` 和坐标。
- `# @D` 属于它前面最近的那个 `>` 环；后面的 `>` 环继承同一组属性。
- `# @H` 表示洞环。原生渲染会保留洞，外层多边形不会把洞重新填满；把环拆成
  独立 `> -G` 分段会丢失这个拓扑关系。
- 一个要素可能由多个环组成。审计时看“环数”和“要素数”是否合理，不要假设二者相等。

按属性抽取子集也应由 GMT 完成，例如抽取 `TYPE=v` 的火山岩环：

```bash
gmt convert geo3al.gmt -STYPE=v > type_volcanic.gmt
```

`-S` 可以匹配 OGR 的 aspatial 值，`name=value` 的形式就是 `TYPE=v`。抽取后的文件
仍是 OGR/GMT，后续也可以继续原生着色。

## 3. CPT 分类匹配

`geoage.cpt` 的条目形如：

```text
Q    255/242/186 ;Quaternary
\N   255/230/25 ;Neogene
Pg   253/154/82 ;Paleogene
```

GMT 6.7 对 `-C` 分类键的实际匹配**不是严格字典查找**，而更接近按 CPT 文件顺序做
前缀匹配。案例 00 实测：

| 数据值 | CPT 中命中项 | 实际颜色 |
|---|---|---|
| `C` | `Cz` | `255/255/191` |
| `P` | `Pg` | `253/154/82` |
| `Pt` | `PtCm` | `254/217/106` |
| `oth` | 无对应项，使用 GMT `gray` | `190/190/190` |

同一份文件若在 Python 里做精确键查找，会得到不同颜色（例如 `C` 命中 Carboniferous、
`P` 命中 Permian）。因此：

- 原生模式以 GMT 的查表结果为准，不要再用 Python 的精确查表结果推断最终颜色。
- 分类值彼此存在前缀关系时，必须检查 CPT 顺序和渲染结果；必要时补充明确的 CPT
  条目，而不是依赖“看起来应该命中”的键。
- `ogr_gmt.py` 的 `unresolved` 是精确审计结果，只用于发现疑似缺项。GMT 可能用前缀
  匹配到别的条目，最终颜色仍要目视或采样核对。

## 4. 何时使用 Python 回退

只有以下需求才使用 `"render": "preprocess"`：

- `cpt_aliases`：需要把数据值显式映射到另一个 CPT 键；
- `missing_colour`：需要指定 Python 侧的兜底色；
- `strict_categories`：要求精确键缺失时直接失败；
- 需要输出一份可人工检查或继续编辑的 `> -G` 分段文件。

回退模式会生成 `build/data/<layer_id>_categories.gmt`，并保留原有洞环顺序，但颜色由
Python 写入每个环头。它适合调试和兼容旧计划，不应作为 OGR/GMT 的默认路径。

```json
{
  "id": "geology",
  "type": "categorical",
  "data": "data/geo3al.gmt",
  "cpt": "data/geoage.cpt",
  "category_field": "GEN_GLG",
  "render": "preprocess",
  "cpt_aliases": {"N": "\\N"},
  "missing_colour": [200, 200, 200]
}
```

原生模式不能静默忽略这些 Python-only 选项：出现时会明确要求改成
`"render": "preprocess"`，避免计划写着别名、图上却仍走 GMT 的原始查表。

## 5. 自检清单

1. 审计通过：没有环缺 `@D`，目标字段没有空值。
2. 生成脚本包含 `aspatial='Z=<字段>'` 和 `fill='+z'`，默认没有 `_categories.gmt`。
3. 图上洞没有被填满，海域和湖泊没有继承相邻陆地的颜色。
4. 抽查 CPT 前缀有歧义的分类，确认颜色与参考图一致。
5. 需要边界线时才加 `pen`；参考命令没有描边时不要按旧默认补 `0.2p,black`。

