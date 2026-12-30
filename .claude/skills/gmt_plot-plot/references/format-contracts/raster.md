# GeoTIFF / PNG / JPEG 栅格

## 检测

- TIFF magic：`II*\x00` 或 `MM\x00*`。
- PNG: `\x89PNG\r\n\x1a\n`。
- JPEG: `\xff\xd8\xff`。

## 读取

有地理参考的 GeoTIFF 可直接交给 PyGMT/GDAL：

```python
fig.grdimage(
    grid="data/image.tif",
    region=[100, 110, 20, 30],
    projection="M12c",
)
```

无地理参考图片必须显式给区域，并按图像模式读取：

```python
fig.grdimage(
    grid="data/photo.png",
    img_in="r",
    region=[0, 10, 0, 10],
    projection="X10c/10c",
)
```

像素处理用 PIL/rasterio，处理完再保存为带地理参考的 TIFF 或网格。

## 约束

- 先确认是“地理栅格”还是“普通图片”。
- `region`、像素尺寸和投影保持一致。
- 不要把 PIL 的 `numpy` 像素数组直接传给 `grdimage`。

## 常见失败

- 把无地理参考 PNG 当成 GeoTIFF。
- `img_in` 与 `region` 不匹配。
- 经纬度方向和像素行方向相反。

## 最小验证

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/detect_format.py data/image.tif
gdalinfo data/image.tif
```
