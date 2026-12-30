# GMT multisegment ASCII

## 检测

- 任意非注释行以 `>` 开头。
- 段头可能带 `-Z`、`-G`、`-W` 等属性。
- 常见扩展名是 `.gmt`、`.txt`、`.dat`，但扩展名不可靠。

## 读取

优先把原始文件路径直接交给 PyGMT：

```python
fig.plot(data="lines.gmt", pen="0.8p,black")
fig.plot(data="polygons.gmt", fill="+z", cmap="geoage.cpt", pen="0.2p")
```

需要 Python 侧处理时，按 `>` 分段解析，逐段读取坐标和段头属性；不要直接
`np.loadtxt` 整个文件。

## 约束

- 每个段内列数一致。
- `-Z` 值与 CPT 的区间要一致。
- 线和面使用不同段属性时，在图层参数中显式说明。
- 经纬度顺序固定为 lon, lat（以及可选的 z）。

## 常见失败

- `>` 行被当成数据，出现 NaN 或字符串错误。
- 多段被合并成一条线，出现跨区域的错误连线。
- 段属性丢失，所有多边形变成同一颜色。

## 最小验证

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/detect_format.py data/lines.gmt
gmt info data/lines.gmt
```
