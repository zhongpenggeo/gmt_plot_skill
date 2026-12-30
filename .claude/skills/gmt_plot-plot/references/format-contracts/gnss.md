# GPS/GNSS 速度场与时序

## 检测

- 表头含 `station`、`site`、`name`。
- 表头含 `ve`、`vn`、`vu` 或 `east`、`north`、`up`。
- 可能含 `se`、`sn`、`su`、`corr` 或置信椭圆参数。

## 读取

站名列通常是字符串，优先用 pandas：

```python
df = pd.read_csv("gnss.csv", comment="#")
print(df.columns.tolist())
lon = df["lon"]
lat = df["lat"]
ve = df["ve"]
vn = df["vn"]
```

确实要 `np.loadtxt` 时显式 `usecols`：

```python
data = np.loadtxt("gnss.txt", comments="#", usecols=(1, 2, 3, 4))
```

速度场箭头需要从分量计算方向/长度，不要假设文件已有 heading。

## 约束

- 统一 `mm/yr` 或 `m/yr` 单位。
- 确认东/北/垂直分量顺序。
- 误差椭圆需要 sigma/correlation 等参数；缺列时不要硬画。
- 站名只用于标注，不参与数值计算。

## 常见失败

- `BJFS` 等站名列导致 `np.loadtxt` 失败。
- `ve/vn` 顺序颠倒，箭头方向错。
- 速度尺度没有乘统一比例，箭头不可读。

## 最小验证

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/detect_format.py data/gnss.csv
python3 -c "import pandas as pd; print(pd.read_csv('data/gnss.csv', comment='#').head())"
```
