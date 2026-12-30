---
name: gmt-plot-plot
description: >
  GMT 绘图流水线的渲染阶段。根据已通过 preflight 的 plan.json 用 PyGMT/模板/手写骨架
  渲染，保存紧凑测量检查点供校验归因。通常在 gmt-plot-pipeline 内运行；只有用户明确要求
  “只改渲染脚本/只重渲染/排查 PyGMT 画法”时才单独使用。
---

# GMT 渲染（阶段卡）

**完整版式细节、raw/categorical 分支、手写规范、参数参考见
`references/full-guide.md`；模板清单在 `references/templates/README.md`。**

## 先分诊

projection 含 `Oa`（斜轴）或 plan 有 `map.oblique` / `layout.panels`：
先读 `references/oblique-mercator.md`，然后**直接跑 closeout**。渲染器默认用 GMT 原生
`-Rwest/south/east/north+r` 矩形框，网格铺满、四角有区域外数据；只有原生框尺寸不匹配
才回退重采样。不要先用 `psbasemap` 试探 `-JOa`（case 11 就是这样耗尽 80 轮的）。

## 入口

写代码前先识别数据格式；读不对数据时不要靠试绘图参数：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/detect_format.py path/to/data --json
```

按输出的 `doc` 打开 `references/format-contracts/<id>.md`，核对读取器、列/分段规则和
失败模式。批量检查契约与 fixtures：

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/check_format_contracts.py
# 有 PyGMT/GMT 时，再把代表性 fixture 真正渲染一次
python3 ${CLAUDE_SKILL_DIR}/scripts/check_format_contracts.py --smoke
```

```bash
# 常规入口（preflight + 渲染 + measure + inspect + finalize）
python3 ${CLAUDE_SKILL_DIR}/../gmt_plot-pipeline/scripts/closeout.py \
    --workdir . --render-plan plan.json

# 调试/原型/单脚本路线
python3 ${CLAUDE_SKILL_DIR}/scripts/render_figure.py plan.json --outdir build
python3 ${CLAUDE_SKILL_DIR}/scripts/render_figure.py plan.json --outdir build/proto \
    --script build/proto/plot.py
python3 ${CLAUDE_SKILL_DIR}/scripts/render_figure.py --list-support
python3 ${CLAUDE_SKILL_DIR}/scripts/render_figure.py plan.json --check [--strict]
```

`render_figure.py` 是代码生成器：写 `build/plot.py` 再执行它，**这个脚本就是交付物**；
`--list-support` 查每种 layer/element 接受的键，未知键会 WARN（`--strict` 失败）。
渲染前自动跑 `check_script.py` AST 检查（不存在的 API、裸 frame 标题、缺失本地 CPT 等）。

## 产物与检查

- `build/plot.py`、`build/out.pdf`（唯一交付 PDF）、`build/manifest.json`、
  `build/steps/NN_*.pdf`、`build/preview/lowres/final.png`、`build/cpt/`
- `build/defects.json` 与 semantic 审计由渲染器自动跑；gate 会打印 G9–G13 与 FAIL 行
- `build/steps/` 数量 = manifest 条目数（compact 通常 1 + raw 图层 + 元素数）
- 最终外观看 `lowres/final.png`；差分图会淡化其他层，只用于定位缺陷

## 路线与兜底

- 结构化（默认）：`render_mode: structured`，能表达就用它，不要抄模板
- raw 图层：单个图层渲染器不支持时，承接一段 PyGMT 代码但仍受 plan 约束
- categorical：OGR/分类多边形用 `categorical` 图层或 `scripts/ogr_gmt.py`
- template / handwritten：渲染器表达不了时，照 `templates/README.md` 的 CONFIG 抄，
  或在 `references/handwritten_skeleton.py` 上写；仍要最小 plan（R27 fallback 必填），
  运行时**不读 plan.json**（页面/图框/字号抄进 CONFIG）
- 探索写 `build/proto/`，`build/out.pdf` 只放交付版；单次渲染超 2 分钟先降分辨率

## 错误处理

PyGMT 异常里有底层 GMT ERROR，读它；同一选项/模块连续失败 2 次停手，按 pipeline
§0.1 查文档或换路线。先用
`../gmt_plot-pipeline/scripts/error_lookup.py --message ... --module ...` 查已验证错误族
（例如 legend 的 `no_clip`、grdcontour 的 `zscale`、表头/站名读取错误），未命中再查
`scripts/api_doc.py` / `api_probe.py` 和 `gmt <module> -?`；不要先读 site-packages 源码。

## 中文与已知缺口

CJK 文字必须 `figure.cjk_ready=true` + `cjk_font`（preflight R16）；细节见
`references/pygmt-gotchas.md` §6。掩膜/纹理/裁剪/部分 3D 仍走模板或手写骨架，
能力边界与已知缺口见 `references/full-guide.md` 的“已知缺口与模板路线”。
