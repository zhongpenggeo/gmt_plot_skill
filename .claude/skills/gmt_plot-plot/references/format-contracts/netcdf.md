# NetCDF / GMT 网格

## 检测

- `.nc`、`.grd`、`.cdf` 扩展名。
- 二进制 magic：`CDF\x01`、`CDF\x02` 或 HDF5 `\x89HDF`。

## 读取

优先直接把路径交给 PyGMT：

```python
fig.grdimage(
    grid="data/dem.nc",
    region=[100, 110, 20, 30],
    projection="M12c",
    cmap="geo",
)
```

需要显式加载时：

```python
grid = pygmt.load_dataarray("data/dem.nc")
fig.grdimage(grid=grid, region=[100, 110, 20, 30], projection="M12c")
```

不要假设 `xarray.open_dataset` 一定有 NetCDF backend；当前环境可能缺少
`netCDF4`/`h5netcdf`。

## 约束

- 先跑 `gmt grdinfo` 或 `pygmt.grdinfo` 检查范围和网格注册方式。
- `grdimage` 接收路径或 `xarray.DataArray`，不接收裸 numpy 数组。
- 网格区域和 `map.region` 必须一致，必要时显式裁剪。
- 注意 CPT 范围与网格 z 范围。

## 常见失败

- `xarray.open_dataset` 报 backend 缺失；改用路径或 `pygmt.load_dataarray`。
- `grdimage` 收到 numpy 数组，报类型错误或画出错误范围。
- 网格是 0–360 经度而区域是 -180–180。

## 最小验证

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/detect_format.py data/dem.nc
gmt grdinfo data/dem.nc
```
