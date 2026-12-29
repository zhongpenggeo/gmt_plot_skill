<!-- 完整阶段手册（原 SKILL.md 正文）。
路径一律相对本技能根目录（${CLAUDE_SKILL_DIR}），不是相对本文件。 -->


# GMT 图件布局校验技能

> **路径约定**：`${CLAUDE_SKILL_DIR}` 由 Claude Code 在加载时替换为本技能目录的绝对路径（即 `.claude/skills/gmt_plot-verify/`）。
> `scripts/...`、`references/...` 相对它；`../gmt_plot-*/...` 是相邻技能。
> 若运行环境未做替换，按本文件所在目录手动代入；**不要假设当前工作目录是技能目录**。

你是一个地学图件排版审阅专家。核心原则：**测量而不是识别**——PDF 里文字有 bbox 和字号、
矢量有路径、位图有位置，比在 PNG 上“找色标”可靠得多；配合渲染器的逐步快照，还能知道
每样东西是哪一层画的。

## 运行

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/measure.py --manifest build/manifest.json --plan plan.json --out defects.json
```

前置依赖：`build/` 必须含 `steps/*.pdf` 与 `manifest.json`——由 `render_figure.py`、
`../gmt_plot-plot/references/handwritten_skeleton.py` 或
`../gmt_plot-plot/references/templates/` 生成。**manifest 必须登记
`plan.json`**（路径字符串即可）；没有 plan 时 measure 直接退出（退出码 2）。

元素身份来自**检查点差分**：第 k 版 PDF 减第 k-1 版，新增的文本/图像/矢量就属于第 k 个
检查点，不需要猜。默认 compact 保留 frame/layout、raw 图层和每个元素；数据层不单独归因，
但 G2/T2/T4 仍量最终 PDF，D1 仍量最后一个 `kind=frame`。`--steps full` 才恢复逐层演进。

## 检查项与容差（本表是唯一真源）

| 编号 | 断言 | 期望 / 容差 | 级别 |
|---|---|---|---|
| G1 | 页面尺寸：固定纸张 vs `PS_MEDIA`；`auto` vs `manifest.page_cm` | 2pt | FAIL |
| G2 | 主图框宽高 vs `map.frame_cm`；认 `re`/四段线 `l`/`qu`；有 `layout.panels` 时逐面板 | 0.20cm | FAIL |
| G3 | 色标 bbox 四边 vs anchor/offset/size | 0.20cm | FAIL |
| G4 | 图例/比例尺/指北针/插图锚点角（只比渲染器能精确控制的轴） | 0.20cm | FAIL |
| G5 | 图例宽、插图/指北针宽高 | 0.25cm | FAIL |
| G5 | 图例高（GMT 自适应，plan 只是估值） | 0.5cm 或 25% | WARN |
| G5 | 比例尺长度（`length_km` / `span_km`） | 10% | WARN |
| G6 | `relations`/`acceptance` 的对齐与堆叠间隙（矢量 bbox，不含文本） | 0.15cm（`tolerance_cm` 可调） | FAIL |
| G7 | raw 图层声明 `geometry.bbox_cm` 时，用该步墨迹 bbox 核对四边 | `tolerance_cm`，默认 0.20cm | FAIL |
| G8 | 数据域：网格覆盖/显示区 NaN/CPT 饱和、表格与震源机制是否落在 region | 覆盖 <90%、NaN >20%、表外 >10% | WARN |
| G9 | 投影：实际 `-R/-J` 绑定到主图/图层/inset；`gmt mapproject -Ww/-Wh` 独立探针 | 命令完全绑定；宽高偏差 >15% | FAIL |
| G10 | 色标：`-C` 文件、CPT 范围/分段/方向、标签、同 spec 图层 CPT 哈希、端点三角 `triangles` ↔ `-D+e` | 与 plan 完全一致 | FAIL（三角不一致：缺 FAIL、多画 WARN） |
| G11 | 图例：实际 step PDF 新增文字与 `items[].text` 的存在性/顺序；命令宽度/锚点 | 逐项一致 | FAIL |
| G12 | 比例尺：实际 `-L` 长度、锚点、偏移、fancy、`unit` ↔ `+u`；有 `length_km` 但未开 `unit` | 与 plan 一致；漏单位告警 | FAIL（unit 不一致）；WARN（未开 unit） |
| G13 | 坐标注记：plan 要求经纬度/坐标标注时，最终 PDF 文本层必须真有坐标标签；`-B` 里 `f` 无 `a` 会关掉全部注记 | 至少 2 个坐标标签 | FAIL |
| L1 | 渲染 stderr 中的 GMT warning | 无 warning | WARN |
| L2 | 渲染 stderr / GMT API 返回的 error | 无 error | FAIL |
| L3 | psconvert / Ghostscript 字体、透明等 warning | 无 warning | WARN |
| L4 | `GMT_Call_Command` 实际 `-R/-J/-C/-B` 与 plan 声明不一致 | 完全一致 | WARN |
| 3D | 最终 PDF ink bbox：页面越界、页边距、内容包围盒 | 越页 >0.05cm / 页边 <0.20cm | FAIL |
| T1 | 字号：逐元素 `font_pt`/`font`、标题/面板标签、`font_sizes` 白名单 | 20% | WARN |
| T2 | 文字两两重叠（只测最终版面） | 面积 2pt² | FAIL |
| T3 | 图例内部：子元素越界、文字压色块、色块互压 | 面积 2pt² | FAIL |
| T3 | 图例行距 < 最大色块高度 | — | WARN |
| T4 | 短文本覆盖同色小实心符号（标签压点） | 文本与符号面积重叠 | FAIL |
| D1 | 文字压 8×8 高密度格（只统计数据步墨迹） | >50% 面积 | WARN |

- **G2**：图框匹配会同时认矩形、四段刻度线和轴对齐四边形；曲线投影只能取包围盒。
  `map.perspective`（3D）没有矩形图框，G2/D1 跳过；但最终 PDF 的 ink bbox 仍检查越页和
  最小页边距，`coverage` 记录 `3D_CONTENT_BBOX=checked`、`3D_VIEW=visual_only`，
  视角/遮挡由视觉 JSON 逐项销号。
  声明 `layout.panels` 时逐个核对面板数量、尺寸和行列间距。
- **G4**：只比较渲染器能精确控制的坐标轴（`CTRL_SIZE`）。由 `relations` 放置的元素
  （`relation.a`）不做 G4——它的位置是运行时按参考元素算出来的，G6 才是它的位置契约。
- **G5 比例尺**：测量前会剔除最外层矩形——GMT 给比例尺画的框比尺身大一圈，不剔除会整体偏
  0.4cm 左右。
- **G6**：`gap_cm` 是数字时按 ±`tolerance_cm` 判定，`[min,max]` 时按区间判定；关联的
  acceptance id 写进缺陷项。`check.type="visual"` 的条目不在 G6 里判，必须在
  `build/visual_check.json` 逐条销号（`PASS` + evidence + 当前 PDF 指纹）。
- **G7/覆盖盲区**：raw 图层若写 `geometry.bbox_cm` 就按 G7 实测；没有声明时写入
  `coverage: RAW_GEOMETRY/unverified`，`requires_visual` 必须指向真实视觉项，finalize
  要求该项的 JSON 证据带存在的 `artifact`。不要把“未测量”写成“通过”。
- **G8**：网格用 `gmt grdinfo -Cn -M` 比较网格/显示区与 plan.region，统计 NaN 比例和
  CPT 饱和；表格用 `gmt select` 统计区外比例，meca 用事件坐标。首版全部 WARN；不支持的
  raw/histogram/plot3d 标为 `unverified`，不猜。斜轴网格跳过显示矩形 NaN 检查。
  渲染前先由 preflight R31 做零 GMT 本地门（文件存在/非空、表格前两列数值坐标）；
  `preflight.py --domain` 或 closeout 默认再跑完整 G8，避免“图框完美但地图是空的”进入渲染。
  数据超出 CPT 时，G8 提示两条收尾：扩 CPT 覆盖数据，或 `colorbar.triangles` 声明端点。
- **G9**：不导入 `render_figure.py`。先按 step 窗口把实际 GMT 命令绑定到图层、inset 或
  页面坐标；再用 `gmt mapproject -Ww/-Wh` 独立比较 `frame_cm`。斜轴原生只核对投影族和
  `w/s/e/n+r` 区域（渲染器可在 ±10° 内调方位角），重采样斜轴标为 `visual_only`；3D 也
  交给视觉，不猜。探针无法执行时写 `unverified`。
- **G10**：色标必须指向计划元素自己的 CPT；dict spec 还会核对生成 CPT 的起止值/分段数、
  `makecpt` 的 `-C/-T/-I`、标签和 `-D+w` 尺寸。若同一 CPT spec 的数据层 CPT 已存在，
  两者哈希必须一致，用来抓“色标画的是 B 图层、地图用的是 A 图层”。端点三角按
  `plan.colorbar.triangles`（false/true/'b'/'f'）核对 `-D+e`：计划要而实际没有是 FAIL，
  计划没声明却多画是 WARN。
- **G11**：用 legend step 与前一 step PDF 的差集提取实际新增文字；缺项、多项、顺序不符
  是 FAIL。PDF 提取不到文字（字体/矢量问题）时写 `unverified`，不伪造 PASS；视觉检查仍
  需要看 crop。命令层同时核对 `-D+w` 宽度和锚点。
- **G12**：只检查实际 `basemap -L` 命令里的 `w<length>`、`+j<anchor>`、`x/y` 和 `+f`。
  **不用 mapproject 反算“真实公里长度”**；投影尺度随纬度变化，单一真值会编造结论。
- **L1–L4**：`render.log` 由渲染器全量落盘。L2 是 FAIL，L1/L3/L4 是 WARN；日志里没有
  `GMT_Call_Command` 时 `RENDER_LOG` 必须是 `unverified`，不能因为文件非空就判 checked；
  这通常说明脚本被 `python build/plot.py` 直接执行，而不是经过带 `GMT_VERBOSE=d` 的包装器。
  手写/模板脚本用
  `pipeline/scripts/run_plot.py`（或 `closeout.py --run-script`）运行，确保
  `GMT_VERBOSE=d` 的 stderr 与 psconvert 警告也进入同一份日志。
- **D1**：把主图框切成 8×8，只统计**数据步**（图层+图框那一版快照）的矢量/文本墨迹，
  取数量最高的 20% 格子为“密集格”。纯栅格底图（没有矢量要素）时检查自动弃权，不会乱报；
  元素可写 `"dense_ok": true` 显式豁免（plan 里要写理由）。
- **T1**：只有没有元素归属的步骤才用全局基础字号，因此有意的 10–12pt 标题不会被误报。
- **T3**：缺陷按“步 + 规则”聚合成一条，不会因为图例有 20 行就刷 20 条。

## 输出

`defects.json` schema v2 每条带 `element_id / rule / expected / observed`；模块级缺陷还带
`step`（`steps/NN_<id>.pdf`）和 `diff`（`preview/diff_NN_<id>.png`），路径相对 `build/`。
顶层还带 `generated_at`、`plan_sha256`、`manifest_sha256`、`final_pdf_sha256` 和
`coverage`（`checked / visual_only / unverified`），其中 `STEP_ATTRIBUTION` 记录
`mode=compact|full|legacy`、`policy` 和 `data_layer_attribution`；finalize 会拒绝跨版本拼接的旧缺陷。
`pdf_probe` 记录最终 PDF 的页数、页面 cm、文字/矢量/位图数量；`log_audit` 记录命令
warning/error/mismatch 汇总；`data_domain` 记录逐层数据范围、NaN、CPT 与 G8 告警；
`semantic_audit` 记录 G9–G13 的 summary/coverage，完整证据在 `build/semantic_audit.json`。
旧 build 缺少日志或数据审计时，对应 coverage 明确写 `unverified`。
退出码：有 FAIL 为 1，否则 0；WARN 不改变退出码。

### 与 finalize 的关系

`finalize.py` 不再把“有 PDF”当作完整图，但门禁优先级是准确性而不是日志完整度。
它要求 `measure` 0 FAIL、`build/semantic_audit.json` 存在且与当前 plan/manifest
指纹一致，并要求 `defects.json` 已合并最新语义审计。`semantic_audit.json` 必须保留
`projection / colorbars / legends / scalebars` 四个独立证据块；缺任一块或语义审计
有 FAIL 仍为 NOT READY。日志与 `log_audit.json` 是辅助证据：缺失、无
`GMT_Call_Command`、或 coverage 为 `unverified` 只记 WARN；日志里实际出现的
GMT error 仍为 FAIL。
视觉销号项还必须写具体 `evidence` 和真实存在的 `reviewed_artifacts`；覆盖盲区项
另外要有真实 `artifact`。这些结构化证据不能用一个“看起来没问题”的总结替代。

```jsonc
{"schema_version":2, "plan":"plan.json", "fail":1, "warn":1,
 "generated_at":"...", "plan_sha256":"...", "manifest_sha256":"...",
 "final_pdf_sha256":"...", "coverage":[{"kind":"RAW_GEOMETRY","status":"unverified",
 "target":"beachball","requires_visual":["A1"]}],
 "pdf_probe":{"pages":1,"page_cm":[18.0,21.2],"text_spans":12,
              "drawings":1920,"images":0},
 "log_audit":{"summary":{"commands":8,"warnings":0,"errors":0,"mismatches":0},
              "command_compare":"full"},
 "data_domain":{"layers":[],"warnings":[],"thresholds":{}},
 "defects":[
   {"severity":"FAIL", "rule":"G3", "element":"cbar_elev",
    "message":"色标实际位置/尺寸与计划不符：Δ(x0,y0,x1,y1)=+0.00, -0.45, +0.00, -0.45 cm",
    "expected":[...], "observed":[...]},
   {"severity":"WARN", "rule":"D1", "element":"label_scs",
    "message":"文本 '南海海盆' 有 100% 面积压在高密度数据区", ...}
 ]}
```

`element` 直接对应 plan 里的 `id`，polish 据此定位字段。

`defects.json` 非空时不要凭感觉改代码——先打开 `element` 对应的 `diff` 图，红色就是该元素
这一步新画的内容。`step`/`diff` 是缺陷定位链接，不是要求每次都浏览整套 PDF；整体轮廓仍看
`preview/lowres/final.png`。

## 边界

- 只读 `crop=False` 的 PDF（唯一例外：auto 页面的 3D 最终 PDF 按 ink 裁边；3D 没有
  矩形图框，G2/D1 跳过，但 G1/ink bbox/视觉覆盖仍执行）。
  **不要读 PNG/JPG 做测量**，也不要把 PS 文本喂给模型。
- measure 只判几何/字号/重叠/密度，**不判内容语义与审美**。内容与观感由 pipeline 阶段四点一
  的视觉自检覆盖；compare 的独立复核是可选旁路，结论只作建议，不改写 measure 的 FAIL。
- 没有 plan / 只有一张位图时：`--allow-no-plan` 只跑 G1、T1、T2。旧的 `verify_plot.py`
  像素检测路线已删除（CV 启发式认不出组件时会和“元素缺失”混为一谈，也给不出 cm 级偏差）；
  这种情况由执行 Agent 直接读图做定性检查，并注明“仅为目视检查”。
- 依赖 Ghostscript：`savefig` 需要它在 PATH（conda 环境的 `bin`），否则渲染阶段就失败。
