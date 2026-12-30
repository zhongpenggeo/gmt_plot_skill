# 通用表格（CSV/TSV/TXT）

## 检测

- 第一行非注释内容可能是表头。
- 逗号、制表符或多个空格分隔。
- 可能有 `#` 注释行、空行、站名/事件名首列。

## 读取

优先用 pandas 显式指定分隔符、注释和列名：

```python
import pandas as pd

df = pd.read_csv(
    "stations.csv",
    sep=",",
    comment="#",
    skip_blank_lines=True,
)
print(df.columns.tolist(), df.head())
```

只有在确认表头、站名列和缺失值都不存在时，才使用：

```python
import numpy as np

data = np.loadtxt("points.xyz", comments="#", usecols=(0, 1, 2))
```

## 约束

- 绘图前显式选择 `x`、`y`、`z` 列。
- 经纬度和投影坐标不能混用。
- 缺失值、空行和重复表头要先处理。
- 站名、事件名等字符串列不能传给 `np.loadtxt`。

## 常见失败

- CSV 被空白分隔读取，整行变成一列。
- 站名列导致 `could not convert string to float`。
- 注释行被当成表头或数据。

## 最小验证

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/detect_format.py data/table.csv
python3 -c "import pandas as pd; print(pd.read_csv('data/table.csv', comment='#').head())"
```
