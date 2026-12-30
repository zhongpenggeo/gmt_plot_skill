# Shapefile / GeoJSON 矢量

## 检测

- Shapefile magic：文件头前四字节 `00 00 27 0a`。
- GeoJSON：JSON 顶层 `type` 为 `FeatureCollection`、`Feature` 或 `GeometryCollection`。

## 读取与转换

优先转换为 OGR/GMT，再交给 PyGMT：

```bash
ogr2ogr -f OGR_GMT data/regions.gmt data/regions.geojson
```

```python
fig.plot(data="data/regions.gmt", fill="+z", cmap="cpt", pen="0.2p,black")
```

需要检查属性时，可先用 geopandas/fiona 读取并打印 CRS、字段名和范围。

## 约束

- Shapefile 必须同时带 `.shp`、`.shx`、`.dbf`；有投影时带 `.prj`。
- 转换前确认 CRS；经纬度顺序通常为 lon, lat。
- 属性字段名在 OGR/GMT 中要能对应分类字段。
- GeoJSON 的坐标顺序与 GMT 预期可能不同，转换后抽查首点。

## 常见失败

- 只复制 `.shp`，GDAL 报 sidecar 缺失。
- 未投影转换导致区域错位。
- GeoJSON 属性字段被当成坐标。

## 最小验证

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/detect_format.py data/regions.geojson
ogrinfo -so data/regions.geojson regions
```
