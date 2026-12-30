# CPT / 配色速查（写 `cmap` / `cpt` 前先看）

机器可读的常用 CPT 注册表：`references/cpt-catalog.json`。它是“范例/查找表”，
不是 GMT 全部 CPT 的清单；每条都带有 `plan_spec`、适用/避免场景和验证状态。

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/cpt_lookup.py --query "地形" --limit 3
python3 ${CLAUDE_SKILL_DIR}/scripts/cpt_lookup.py --query "大地电磁"
python3 ${CLAUDE_SKILL_DIR}/scripts/cpt_lookup.py --show terrain_global_geo --json
python3 ${CLAUDE_SKILL_DIR}/scripts/cpt_lookup.py --validate
python3 ${CLAUDE_SKILL_DIR}/scripts/cpt_lookup.py --self-test
# GMT 环境内再跑一次真实 makecpt 验证；外部 CPT 会标记为 skipped
python3 ${CLAUDE_SKILL_DIR}/scripts/cpt_lookup.py --verify --verbose
```

先查推荐，再按实际数据改 `range`；不要因为查到了名字就跳过数据范围检查。

来源：GMT 6.7 内置 CPT 列表、GMT 中文手册「内置 CPT」「CPT 类型」、
Thyng et al. (2016) *True Colors of Oceanography*、Matplotlib「Choosing Colormaps」、
Crameri SCM。文中出现的 CPT 名字都在本机 GMT 6.7 上 `gmt makecpt -C<name>` 验证过
（2026-12-30；注册表中的内置/geological 条目再次验证）。

## 1. 场景 → CPT

| 数据 | 推荐 CPT | 说明 |
|---|---|---|
| 海底地形/水深 | `gebco`、`ibcso`、`bathy`、`abyss` | `gebco`/`ibcso` 是完整色标；`abyss` 只适合深海 |
| 陆地高程 | `elevation`、`relief`、`terra` | `elevation` 是通用陆地色标 |
| 全球地形 | `geo`、`earth`、`etopo1`、`topo`、`globe`、`world` | `geo` 是海陆合并的默认选择 |
| 地震成像/速度异常 | `seis` | 发散：蓝—白—红 |
| 极化/正负异常（非地震） | `polar` | 发散，端色比 `seis` 更饱和 |
| 大地电磁视电阻率 | `turbo`（跨数量级时先 log10），或 `viridis`/`batlow` | 优先保持可读性；不要用彩虹色带表达正负异常 |
| MT 相位/角度 | `phase` | **循环色标**，0° 与 360° 同色；range 通常 `[0, 360, …]` |
| MT 阻抗实部/虚部/残差 | `seis` | 正负异常，range 必须关于 0 对称 |
| 中性/不确定度/掩膜 | `gray`、`batlow` | 辅助量优先中性顺序型；不要用语义色标抢主信息 |
| 分类数据（岩性/土地利用） | `categorical` + `cpt_aliases` | 离散色块，**不能插值** |
| 地质年代（纪/代/宙） | `GTS2012_periods`、`GTS2012_eras`、`GTS2012_eons` | 从 GMT sharedir 的 `cpt/geological/` 解析；不能只写短名 |
| Exxon 年代/层序 | `Exxon88` | 同样从 sharedir 复制到 `data/` 后使用 |
| 中国地质图岩性 | `geoage` | 外部依赖；需用户同意后从 GMT 中文社区下载，不能伪造路径 |
| 通用顺序型 | `batlow`、`oleron`、`hawaii` | 前两个是 SCM，感知均匀、灰度友好 |

`gmt makecpt -C<name>` 对 SCM 名字（`batlow`、`vik`、`roma`…）直接可用，不需要写
`SCM/` 前缀。

## 2. 三条硬规则

1. **发散色标必须对称于 0**。`seis`/`polar`/`vik`/`roma` 这类色标的白色在正中；
   如果 `range` 是 `[0, 100]`，白色就跑到 50，读者会把“无异常”读成 50。
   写 `range=[-100, 100, 20]`，或把数据整体平移后注明。
2. **循环色标只用于相位/角度**（方位角、相位、经度环绕）。对线性量用循环色标，
   首尾同色会造出假梯度。
3. **分类数据不插值**。分类 CPT 每个区间是整段颜色；`continuous: false` 时不要
   期待平滑过渡，也不要拿它画连续场。

补充：顺序型要**单调明度**（灰度打印仍可读）；避免彩虹系（`rainbow`/`jet`）作为
定量场默认色标，除非用户明确要求；正负异常不要用顺序型色标。

## 3. plan 里怎么写

```json
"layers": [
  {"id": "topo", "type": "grdimage", "grid": "data/topo.nc",
   "cmap": {"base": "geo", "range": [-8000, 3000, 500], "reverse": false}},
  {"id": "anom", "type": "grdimage", "grid": "data/grav.nc",
   "cmap": {"base": "seis", "range": [-40, 40, 4]}}
],
"elements": [
  {"id": "cbar", "type": "colorbar", "cpt": {"base": "seis", "range": [-40, 40, 4]},
   "label": "Gravity anomaly (mGal)", "anchor": "MR", "offset_cm": [0.8, 0],
   "size_cm": [0.35, 6.0]}
]
```

- `cmap` 写字符串 = 直接使用内置名，色标标注是 CPT 自身区间（常常是 0–1 或 −1–1）；
  **给了数据范围就写字典** `{"base", "range", "reverse", "continuous"}`，渲染器会落成
  `makecpt` 文件，标注才是真实数据区间。
- 色标元素 `cpt` 与图层的 `cmap` 用同一个 spec，保证图例和图层一致。
- 分类图层用 `{"type": "categorical", ...}`，默认由 GMT 原生按 aspatial 属性查
  CPT；只有在需要 `cpt_aliases` 等 Python 回退选项时才写 `"render": "preprocess"`。
  见 `../../gmt_plot-plot/references/categorical-ogr-gmt.md`。

## 4. 色标端点三角（under/over）

GMT **不会**因为数据超出 CPT 范围自动加三角。三角是显式显示选项：

- `gmt colorbar -D...+e`（`+eb` 只画背景端、`+ef` 只画前景端；高度默认半条宽）；
- PyGMT `fig.colorbar(..., bg_triangle=True, fg_triangle=True)`，两者默认 `False`；
- 颜色取 CPT 的 `B`/`F` 行；没有 B/F 时用系统默认色。

语义：三角表示“这一端还有 under/over 颜色”，超出 CPT 的数值会被涂成 B/F 色。
所以只有当**数据确实越界**或**需求/参考明确要显示 under/over** 时才打开；
“参考图里有”不算需求，先看请求文字。

plan 写法（`false` 是默认，可省略）：

```json
{"id": "cbar", "type": "colorbar", "cpt": {"base": "geo", "range": [0, 1700, 100]},
 "triangles": true, "label": "Elevation (m)"}
```

| `triangles` | 效果 |
|---|---|
| `false` / 省略 | 方头色标（默认） |
| `true` / `"both"` | 两端都画（颜色取 CPT 的 B/F） |
| `"b"` | 只画低值端（background） |
| `"f"` | 只画高值端（foreground） |

G8 报“数据范围超出 CPT”时有两个合法收尾：扩 CPT 覆盖数据，或声明
`triangles=true` 把越界色显式表达出来。G10 会核对 plan 与实际命令
（`+e` / `bg_triangle`）是否一致。

## 5. preflight R22 能提醒什么

R22 只查可判定的部分（WARN）：

- `cmap`/`cpt` 的 `base` 是发散色标（`seis`/`polar`/SCM 发散名），且
  `range` 不跨 0，或中心偏离 0 超过 25% 跨度；
- `range` 不是递增区间。

有意为之的单侧范围（例如用 `seis` 画 0–700 km 深度）在 spec 里写 `note` 即可豁免：

```json
"cpt": {"base": "seis", "range": [0, 700, 100],
        "note": "depth uses the blue-white-red scale by convention"}
```

它判断不了：色标与数据分布是否匹配、分类色板是否够区分、是否该用循环色标
（需要数据语义）。这些靠需求描述和视觉复核。

## 6. 来源

- GMT 中文手册·内置 CPT: https://docs.gmt-china.org/latest/cpt/builtin-cpt/
- GMT 中文手册·CPT 类型: https://docs.gmt-china.org/latest/cpt/
- Thyng et al., True Colors of Oceanography: https://tos.org/oceanography/assets/docs/29-3_thyng.pdf
- Matplotlib·Choosing Colormaps: https://matplotlib.org/stable/users/explain/colors/colormaps.html
- Crameri SCM: https://www.fabiocrameri.ch/colourmaps/
