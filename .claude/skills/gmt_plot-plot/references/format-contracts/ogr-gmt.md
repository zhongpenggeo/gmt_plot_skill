# OGR/GMT 分类多边形

## 检测

- 文件头出现 `# @D` 属性列定义或 `# @H` 头行。
- 后面是 `>` 分段和坐标行。
- 常见于地质图、岩性图、构造分区图。

## 读取

默认直接交给 GMT/PyGMT，保留洞和属性：

```python
fig.plot(
    data="geo3al.gmt",
    aspatial="TYPE",
    fill="+z",
    cmap="geoage.cpt",
    pen="0.15p,black",
)
```

属性列名来自 `@D`。没有 `@D` 时，先读 `@H` 和列顺序，不要猜分类字段。

## 约束

- 分类字段与 CPT 的键匹配。
- 洞（hole）和多环拓扑必须保留。
- 需要抽取子集时先写新 OGR/GMT 文件，再绘图；不要悄悄丢属性行。
- `@D`/`@H` 行不能被普通数值读取器吞掉。

## 常见失败

- 用 `np.loadtxt` 读取，属性行变成 NaN。
- `aspatial` 字段名写错，整张图同色。
- 预处理只保留外环，洞被填实。

## 最小验证

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/ogr_gmt.py data/geo.gmt --json
gmt info data/geo.gmt
```
