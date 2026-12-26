# GMT / PyGMT 资源索引

> **数据下载参考**: 具体可用的数据集名称、分辨率和下载方式请查阅下载技能的 `../../gmt_plot-download/references/datasets.md`。本文档聚焦模块、CPT 和文档资源。
> **本流水线用 PyGMT 0.19 + GMT 6.7**：下表列出 PyGMT 调用；Python 参数名与 GMT 短选项一一对应，frame 字符串语法完全相同。

## 官方资源

- **PyGMT 文档**（优先）: https://www.pygmt.org/latest/
- **PyGMT 源码**: https://github.com/GenericMappingTools/pygmt
- **GMT 源码**: https://github.com/GenericMappingTools/gmt
- **GMT 英文手册**: https://docs.generic-mapping-tools.org/latest/
- **远程数据集**: https://www.generic-mapping-tools.org/remote-datasets/
- **GMT 官方论坛**: https://forum.generic-mapping-tools.org/

## 本地资源定位

先拿路径，再只查已知目录，不要扫描文件系统根目录：

```bash
SHARE="$(gmt --show-sharedir)"
EXAMPLES="$(dirname "$SHARE")/doc/gmt/examples"
USER="$(gmt --show-userdir)"
```

数据只从 `workspace/data/`、`workspace/derived/`、`build/data/`、plan 所在目录和
`gmt --show-userdir` 中查找。需要文件列表时优先 `rg --files <已知目录>`；本地目录搜索
前仍要告知用户并获同意，禁止对文件系统根目录执行递归查找。

## 中文社区资源

- **GMT 中文社区主页**: https://gmt-china.org/
- **GMT 中文手册**: https://docs.gmt-china.org/latest/
- **GMT 中文数据集**: https://docs.gmt-china.org/latest/dataset/
- **GMT 中文社区 GitHub**: https://github.com/gmt-china

## 常用模块速查

| PyGMT 调用 | GMT 模块 | 功能 | 渲染器支持 |
|-----------|---------|------|-----------|
| `fig.basemap` | `basemap` | 投影、边框、刻度 | ✅ frame 图层 |
| `fig.coast` | `coast` | 海岸线、国界、河流 | ✅ |
| `fig.grdimage` | `grdimage` | 网格渲染（地形/重力） | ✅ |
| `fig.plot` | `plot` | 点、线、符号、断层 | ✅ |
| `fig.text` | `text` | 文本标注 | ✅ |
| `fig.colorbar` | `colorbar` | 色标 | ✅ element |
| `fig.legend` | `legend` | 图例 | ✅ element |
| `fig.basemap(map_scale=...)` | `basemap -L` | 比例尺 | ✅ element |
| `fig.directional_rose` | `basemap -T` | 指北针 | ✅ element |
| `fig.inset` | `inset` | 插图 | ✅ element |
| `pygmt.makecpt` | `makecpt` | 生成 CPT | ✅（dict CPT） |
| `fig.meca` | `meca` | 震源机制（沙滩球） | ✅ meca 图层 |
| `fig.grdcontour` | `grdcontour` | 网格等值线 | ✖ 手写 |
| `fig.grdview` | `grdview` | 三维地形 | ✖ 手写 |
| `fig.subplot` | `subplot` | 多面板 | ✖ 手写（已知缺口） |
| `pygmt.surface` / `triangulate` / `nearneighbor` | 同名 | 网格化 | 预处理 |

## CPT (色标) 常用选项

GMT 内置很多 CPT：
- `geo`: 地理地形用色
- `topo`: 地形用色
- `globe`: 全球地形用色
- `relief`: 地形渲染
- `seis`: 地震用色
- `polar`: 两极红蓝色标
- `rainbow`: 彩虹色
- `jet`: Jet 色标
- `hot`: 热度色标
- `cool`: 冷色标
- `haxby`: Haxby 海洋色标
- `no_green`: 无绿色彩

> 场景 → CPT 的推荐表和发散/循环/分类三类规则见 plan 技能的
> `../../gmt_plot-plan/references/cpt-guide.md`；`rainbow`/`jet` 不建议作为定量场的默认色标。

查看所有内置 CPT：`gmt makecpt -C` 后 Tab 补全，或 `ls "$(gmt --show-sharedir)/cpt"`。

**在 plan.json 里写 CPT**：

```jsonc
// 只写名字：按 CPT 自身区间标注（内置 CPT 常常是 0–1，数值就不对了）
"cmap": "geo"

// 有明确数据范围：渲染器用 makecpt 生成文件，标注真实范围（推荐）
"cpt": {"base": "geo", "range": [-8000, 8000, 1000]}
```

## 中文文本（CJK）

GMT 6.7 不自动支持中文。只把 `FONT_TITLE`/`FONT_LABEL` 指到中文字体（如
`Droid Sans Fallback`）仍然会在 PDF 里得到 `ä¸­...` 乱码；即使设置
`PS_CHAR_ENCODING` 也不够。完整链路至少包括：

1. 在 `~/.gmt/PSL_custom_fonts.txt` 注册可用的 CJK 字体（名字带 `--UniGB-UTF8-H`
   或 `-V` 后缀，最后一列写 1）；
2. 给 Ghostscript 配 `cidfmap`（把 PostScript 的 CID 字体名映射到本机字体文件）；
3. 让 psconvert 把 `cidfmap` 所在目录传给 Ghostscript（`-C-I<目录>`；PyGMT 用
   `savefig(gs_option="-I<目录>")`），否则字体注册了也仍是乱码；
4. 设置 `PS_CHAR_ENCODING=Standard+`（绕过 GMT 6.x 的 `psl_fix_utf8` 乱码 bug）。

这不是本流水线会自动改的用户环境：由用户自己或用户指挥的 agent 按
<https://docs.gmt-china.org/latest/chinese/> 配置，技能不代配。因此 preflight 的 R16
要求：plan 里出现图上中文（title/label/frame/text）时，必须写

```json
"figure": {"cjk_ready": true, "cjk_font": "STSong-Light--UniGB-UTF8-H"}
```

`cjk_font` 必须是 `PSL_custom_fonts.txt` 里注册的 `*-UniGB-UTF8-H` 名字，不是
`Noto Sans CJK SC` 这类系统字体族名（GMT 会按空格把它拆成字体 `Noto` 和颜色
`Sans`）。否则直接 FAIL，提示要么先配环境，要么改用英文标签。内置范例一律用英文，
避免乱码图被当成成功。

## 获取最新文档

1. **Context7 查 PyGMT**（首选）：`resolve-library-id "PyGMT"` → `query-docs "/GenericMappingTools/pygmt"`
2. Context7 查 GMT：`/GenericMappingTools/gmt`
3. WebFetch：https://www.pygmt.org/latest/api/ 或 https://docs.generic-mapping-tools.org/latest/
4. 拿不准时用 `verbose="d"` 让 PyGMT 打出底层 GMT 命令，再对照文档
