# 地震目录与震源机制

## 地震目录

常见列：`event_id`、`time`、`longitude`、`latitude`、`depth`、`magnitude`。

```python
import pandas as pd

df = pd.read_csv("events.csv", comment="#")
fig.plot(
    x=df["longitude"],
    y=df["latitude"],
    fill="+z",
    cmap="seis",
    style="c0.2c",
    pen="0.2p,black",
)
```

先确认震级、深度单位；不要把事件名首列交给 `np.loadtxt`。

## 震源机制

单事件建议用 dict/DataFrame，避免把裸字符串解释成文件名：

```python
event = {
    "longitude": 103.2,
    "latitude": 30.1,
    "depth": 12.0,
    "strike": 210,
    "dip": 45,
    "rake": -90,
    "magnitude": 5.4,
}
fig.meca(spec=event, scale="1c+m", convention="aki")
```

确认 `convention` 与数据列含义一致；确认 `scale` 与图例大小一致。

## 常见失败

- `fig.meca("lon lat ...")` 被当成文件路径。
- 震级列被误用为深度。
- 目录头/注释行导致列数漂移。
- 震源机制 convention 与 strike/dip/rake 定义不匹配。

## 最小验证

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/detect_format.py data/events.csv
python3 ${CLAUDE_SKILL_DIR}/scripts/detect_format.py data/meca.csv
```
