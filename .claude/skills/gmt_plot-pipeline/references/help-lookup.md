# 参数不确定时：离线帮助查找阶梯

这张卡片解决一类失败：模型知道“GMT 有文档”，却在 `-JOa`/`-R`/`-B` 这类参数上
反复试矩阵，最后耗尽预算。评测 workspace 通常**断网**，本地 conda 的 GMT 也
**没有**模块 man page / HTML；唯一可靠的离线权威是模块自带的 `-?` 帮助。

核心原则：**先判断问题类型，再查对应来源；查完写结论，只做一次最小验证。**
不要用参数组合代替理解。

## 0. 先判断问题类型

| 问题 | 例子 | 首选来源 |
|---|---|---|
| 已出现 traceback/报错 | `unexpected keyword argument 'no_clip'` | `scripts/error_lookup.py --message ... --module ...` |
| 选项是否存在、取值、修饰符 | `-B` 能否写 `+t`；`grdtrack` 有没有 `-N` | `gmt <module> -?` |
| 两个选项的组合语义 | `-JOa` + `-R...+r`；区域是经纬度还是斜坐标 | 同一份帮助的 `-J` **和** `-R` 两节 |
| PyGMT 参数名/类型/默认值 | `cmap=` 收 dict 还是文件；`series=` 怎么写 | `scripts/api_doc.py pygmt.Figure.<method>` |
| 版面、色标、图例、已知坑 | 色标字号被缩放、图例压字 | 技能 `references/` |
| 官方教程/图库示例 | 完整配方 | 联网时查官网；断网不要依赖 |

## 1. 模块帮助：落盘一次，分段读

如果已经有报错，先查错误族，不要从参数矩阵重新开始：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/error_lookup.py \
  --message "<traceback 最后一段>" --module pygmt.Figure.<method>
```

命中后按 `repair.instruction` 改一次；未命中再查下面的模块帮助/PyGMT docstring。

`-?` 与 `--help` 输出相同（实测 `psbasemap` 426 行）。**不要每次重跑**，也不要
把整份帮助塞进上下文：

```bash
mkdir -p build/proto
gmt psbasemap -? 2>&1 | col -b > build/proto/help_psbasemap.txt
grep -n -A35 'Oblique Mercator' build/proto/help_psbasemap.txt
grep -n -A15 -- '-R<west>'      build/proto/help_psbasemap.txt
```

规则：

1. 用选项锚点 grep，读**整节**；涉及两个选项时两节都读。
2. 关键句可能相距很远。Oblique Mercator 就是例子：`-J` 段说
   “Specify region in oblique degrees OR use `-R<...>+r`”，`-R` 段才解释 `+r`
   表示“左下/右上角围成的矩形”。
3. 只信当前版本（GMT 6.7）的输出；不要凭记忆补参数。
4. 帮助里的 `[Default ...]`、`+modifier` 和大小写差异都要读——它们常是报错来源。

## 2. PyGMT：用 `api_doc.py` 读 docstring，不读源码

首选统一入口（离线、不会读 `site-packages` 源码）：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/api_doc.py pygmt.Figure.grdimage
python3 ${CLAUDE_SKILL_DIR}/scripts/api_doc.py pygmt.Figure.colorbar --section Parameters
python3 ${CLAUDE_SKILL_DIR}/scripts/api_doc.py pygmt.Figure.grdimage \
  --max-chars 0 --out build/proto/api_grdimage.txt
```

需要同时看签名、参数名和版本，或环境里没有 PyGMT 时，走 `api_probe.py`：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/api_probe.py pygmt.Figure.grdimage --json
python3 ${CLAUDE_SKILL_DIR}/scripts/api_probe.py --list-snapshots
python3 ${CLAUDE_SKILL_DIR}/scripts/api_probe.py pygmt.Figure.grdimage \
  --snapshot ${CLAUDE_SKILL_DIR}/references/api-snapshots/pygmt-v0.19.0-gmt-6.7.0.json
```

快照是**当前环境生成、按 PyGMT/GMT 版本绑定**的签名索引，不是手写 API 大全；
版本变化后应重新生成：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/api_probe.py --write-snapshot
```

它只输出 `signature`、`inspect.getdoc()` 和 PyGMT 版本。先看参数名、类型、默认值，
再用 `gmt <module> -?` 对照底层选项。不要用 `sed`/`grep` 打开
`site-packages/pygmt/src/*.py` 作为第一手段；只有 docstring 明确缺失、且已有实际
报错证据时，才允许按函数名 grep 源码，并在 `help_notes.md` 记录为什么必须读。

常见首查对象（先查方法 docstring，不要反推 renderer 源码）：

| 问题 | 首查命令 |
|---|---|
| 地图框、`-R/-J/-B`、比例尺 | `api_doc.py pygmt.Figure.basemap --section Parameters` |
| 网格着色、CPT/shading/透明度 | `api_doc.py pygmt.Figure.grdimage --section Parameters` |
| 色标位置、厚度、标签 | `api_doc.py pygmt.Figure.colorbar --section Parameters` |
| 图例 spec、锚点、行距 | `api_doc.py pygmt.Figure.legend --section Parameters` |
| 震源机制球参数 | `api_doc.py pygmt.Figure.meca --section Parameters` |
| 3D 曲面视角/高程 | `api_doc.py pygmt.Figure.grdview --section Parameters` |

```bash
python3 - <<'PY'
import inspect, pygmt
print(inspect.signature(pygmt.Figure.grdimage))
print(pygmt.Figure.grdimage.__doc__[:4000])
PY
```

- `help(pygmt.Figure.grdimage)` 也可以，但会进 pager；脚本里优先用 `api_doc.py`。
- PyGMT 参数名不一定等于 GMT 选项名（例如 `textfiles=` 走文件输入，
  `cmap=` 可接文件名/CPT/dict）；以 docstring 为准。
- `render_figure.py --list-support` 是渲染器自己的能力清单；先查它和生成的
  `build/plot.py`，不要先读 `render_figure.py` 源码。只有渲染器行为与 schema
  冲突时才按函数名 grep，并记录证据。

## 3. 本地安装文档：先确认存在

```bash
gmt --show-sharedir
rg --files "$(gmt --show-sharedir)" | rg -i 'psbasemap' | head
man -w gmt-psbasemap || echo 'no module man page'
```

实测 conda 的 GMT 6.7：没有 `man gmt-psbasemap`，`share/` 下也没有模块 HTML。
**不要假设 `man` 或本地 HTML 可用**；`gmt <module> -?` 才是保底来源。

## 4. 官方文档：只在允许联网时

- GMT: <https://docs.generic-mapping-tools.org/latest/>
- PyGMT: <https://www.pygmt.org/latest/>

评测默认断网；`curl` 失败不是“文档不存在”，不要在这上面反复花调用。
需要联网查时先确认网络策略，或直接走 `-?`。

## 5. 查完落一条结论

在 `build/proto/help_notes.md` 记：

```text
问题：-JOa 的区域 +r 是什么？
结论：+r 表示 -R 给的是斜坐标平面矩形的左下/右上角，不是经纬度框。
依据：gmt psbasemap -? 的 -J 段与 -R 段；-R160/220/20/30+r 报 South outside -90..90。
下一步：地理区域不加 +r；要矩形框就用 mapproject 求包围盒再 -R x0/x1/y0/y1。
```

没有这条结论，不要开始改代码。

## 6. 最小验证：一次只回答一个问题

```bash
# 只跑 basemap，看投影是否成立/比例尺，不生成交付 PDF
gmt psbasemap -R... -JOa... -Baf -P -Vd >/dev/null 2>build/proto/check.log
grep -E 'Map scale|WxH|ERROR' build/proto/check.log
# 或只问角点坐标
printf '160 20\n220 30\n' | gmt mapproject -JOa... -R...
```

- 一次只改一个选项；不要同时改投影、区域、方位角。
- 结果追加进 `help_notes.md`，再决定下一步。
- 1 次查文档 + 1 次最小验证仍不成立：按 pipeline §0.2 停手，换渲染器/
  模板，或带证据问用户。

## 7. 反模式

- 方位角 4 组 × 区域 4 种 × 中心经度 2 种地跑参数矩阵；
- 断网还反复 `curl` 官方文档；
- 只 grep 帮助里的一个片段，没读完整节；
- 把 426 行帮助整份读进上下文，挤掉 plan 和数据信息；
- 查到了结论却继续试下一组参数，不落 `help_notes.md`。
