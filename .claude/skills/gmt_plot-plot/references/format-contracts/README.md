# 地学数据格式契约

本目录解决“数据读不对，后面的绘图参数再对也没用”的问题。每个契约都包含：

- 文件检测信号
- 推荐读取器与备选读取器
- 列/分段/属性必须满足的约束
- 已知失败模式
- 最小绘图提示
- 可测试 fixture

## 使用顺序

1. 先跑检测器，不要凭扩展名猜：
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/scripts/detect_format.py path/to/data
   ```
2. 按输出打开对应 `format-contracts/<id>.md`。
3. 先验证读取后的列名、行数和坐标范围，再写 PyGMT。
4. 渲染失败时，用 `gmt_plot-pipeline/scripts/error_lookup.py` 查错误族。

## 契约清单

| id | 典型文件 | 首查 |
|---|---|---|
| `gmt-segments` | `.gmt`、`.txt`、`.dat` | `>` 段头和段属性 |
| `ogr-gmt` | 地质/分类多边形 `.gmt` | `@D`、`@H`、分类字段 |
| `tabular` | CSV/TSV/TXT | 注释、表头、站名列、列映射 |
| `netcdf` | `.nc`、`.grd` | 直接传路径或 `pygmt.load_dataarray` |
| `raster` | GeoTIFF/PNG/JPEG | 是否有地理参考，`img_in`/`region` |
| `vector` | Shapefile/GeoJSON | CRS、完整 sidecar 文件、`ogr2ogr` |
| `seismicity` | 地震目录 | lon/lat/depth/magnitude 列 |
| `meca` | 震源机制 | strike/dip/rake、convention、scale |
| `gnss` | GPS/GNSS 速度/时序 | 站名列、ve/vn/vu、误差列 |
| `waveform-phase` | 波形/震相 | 采样率、时间基准、道偏移 |

机器可读注册表是 `contracts.json`；fixture 与期望映射在 `fixtures/expected.json`。
检查全部契约和检测器：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/check_format_contracts.py
python3 ${CLAUDE_SKILL_DIR}/scripts/check_format_contracts.py --smoke
```

## 硬规则

- 先读取和检查，再绘图；不要用 `try/except` 掩盖列错误。
- 不用 `np.loadtxt` 读取带站名、事件名、注释头或 `>` 段头的业务文件。
- 不把裸 `numpy.ndarray` 传给 `grdimage`；要么传文件路径，要么构造 `xarray.DataArray`。
- 不假设 `xarray.open_dataset` 能读所有 NetCDF；当前环境可能没有 NetCDF backend。
- 转换 Shapefile/GeoJSON 时检查 `.prj`、CRS 和所有 sidecar 文件。
- 业务格式有专门契约时，不要退回通用 `tabular` 猜测。
