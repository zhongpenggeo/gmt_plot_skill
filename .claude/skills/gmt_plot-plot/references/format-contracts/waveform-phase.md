# 波形与震相拾取

## 检测

- 文本表头含 `time`、`amplitude`、`trace`、`phase`、`pick`。
- 扩展名为 `.sac`、`.mseed`。
- 可能是多道波形或单道时间序列。

## 读取

SAC/miniSEED 用 ObsPy 读取并显式取时间轴：

```python
from obspy import read

st = read("data/waveform.mseed")
tr = st[0]
time = tr.times()
amplitude = tr.data
```

导出的 CSV 用 pandas：

```python
df = pd.read_csv("waveform.csv")
fig.plot(x=df["time"], y=df["amplitude"], pen="0.5p,black")
```

震相拾取点按同一时间基准映射：

```python
fig.plot(x=pick_times, y=pick_amplitudes, style="i0.25c", fill="red")
```

## 约束

- 确认采样率、时间零点、单位。
- 多道波形用 offset 分开，不要直接叠画。
- 震相拾取和波形必须使用同一个时间轴。
- 大范围绝对时间先转相对时间以保持可读性。

## 常见失败

- 把 SAC/miniSEED 当文本读。
- 多道波形共用 y 轴，无法区分。
- 拾取点用行号而非时间。

## 最小验证

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/detect_format.py data/waveform.csv
python3 -c "import pandas as pd; print(pd.read_csv('data/waveform.csv').head())"
```
