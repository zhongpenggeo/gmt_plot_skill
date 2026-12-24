# 坐标轴 / 对数轴 / 频谱速查（写 XY 图或剖面图前先看）

来源：GMT 6.7 `-JX` 文档、GMT 中文手册 `-JX`、SOEST OCN Data Analysis「Spectrum」、
GMT 官方 ex03（重力功率谱）。对数轴语法与示例已在本机 GMT 6.7 + PyGMT 0.19 验证
（2026-12-24）。

## 1. 先决定要不要对数

| 图件 | 默认 | 什么时候不用默认 |
|---|---|---|
| 功率谱密度（PSD）、振幅谱 | **log-log** | 想强调“能量主要落在哪段频率”时，用保方差画法：x 对数频率、y = PSD×f 线性 |
| 频率–相干性/相位 | 线性 y（0–1 或 −180–180） | 相干性跨多个量级时才对数 |
| 时间序列、剖面 | 线性 | 量级跨 2 个数量级以上才考虑对数 |
| 拟合/残差、误差棒 | 线性 | 残差跨多个量级时用 log 绝对残差并注明 |
| 粒径/颗粒累积曲线 | 对数粒径 | 累积百分比仍线性（或用概率轴） |

判断口诀：**“看形状/幂律” → log-log；“看能量分布” → 保方差；“看数值大小” → 线性。**

## 2. GMT/PyGMT 语法

`-JX<宽>[l|p<幂>][/<高>[l|p<幂>]]`，在 plan 的 `map.projection` 里写 `X...`（不带 `-J`）：

| 写法 | 含义 |
|---|---|
| `X10c/6c` | 线性 x、线性 y，10×6cm |
| `X10cl/6c` | x 为 log10 |
| `X10c/6cl` | y 为 log10 |
| `X10cl/6cl` | 双对数 |
| `X10cp0.5/6c` | x 用 0.5 次幂坐标 |

```python
fig.basemap(region=[0.01, 1, 1e-4, 1e2], projection="X10cl/6c",
            frame=["afg", "WSne"])
```

对数轴的 `region` 下界必须 > 0；含 0 或负值时先整体平移，并在轴标题里注明
（如 `Depth below seafloor (m, +1000 offset)`）。对数轴主刻度按 10 的幂，`g` 加次刻度。

## 3. 保方差画法（variance-preserving）

PSD 的 log-log 图里，面积不代表能量；要回答“能量主要分布在哪个频段”，画

```
x = log10(f)        （或对数轴）
y = PSD(f) * f      （线性轴）
```

此时曲线下面积正比于各频段方差贡献。GMT demo 里常用这种画法；轴标题写
`f × PSD` 或 `Variance contribution`，不要沿用 `PSD`。

## 4. preflight R23 能提醒什么

- `projection` 是 `X...l...`，而 `map.region` 对应轴的下界 ≤ 0 → WARN；
- 只对 `-JX` 生效，地图投影不检查。

它判断不了“该不该用对数”“保方差还是 log-log”——这是设计判断，写进 plan 的
`notes` 或图注里。

## 5. 来源

- GMT 6.7 `-JX`: https://docs.generic-mapping-tools.org/6.7/reference/map-projections.html
- GMT 中文手册·`-JX`: https://docs.gmt-china.org/latest/proj/Jx/
- SOEST Spectrum: https://currents.soest.hawaii.edu/ocn_data_analysis/_static/Spectrum.html
- GMT ex03（功率谱/相干性）: https://docs.generic-mapping-tools.org/6.7/gallery/ex03.html
- Matplotlib PSD demo: https://matplotlib.org/stable/gallery/statistics/psd_demo.html