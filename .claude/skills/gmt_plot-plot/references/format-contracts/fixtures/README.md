# 格式契约 fixtures

这些文件只用于验证“检测器能把文件送到正确契约”，不是完整的地学数据集：

- 文本 fixture 同时覆盖表头、注释、`@D/@H`、`>` 分段、站名和震相列。
- `tiny_grid.nc` 是 GMT `grdmath` 生成的 3×3 最小网格，用于 NetCDF magic 和读取路径。
- `tiny.png` 是 1×1 PNG，用于 raster magic。
- `expected.json` 是 fixture → contract id 的期望映射。

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/check_format_contracts.py
```
