# cases/ — 回归案例集

每个 case 一个目录，三个文件：

```
<case>/plan.json    期望：画布、布局、元素、每项的最低要求
<case>/render.py    plan.json → build/out.pdf（PyGMT，crop=False + PS_MEDIA）
<case>/check.py     build/out.pdf × plan.json → PASS / FAIL
```

约定：

- **渲染一律 `crop=False`**。裁边会改变页面原点，测量就失去绝对坐标；交付时才裁。
- **check.py 不许做图像识别**。文本用 PDF 的 span，几何用矢量线段/矩形。认不出来的东西就是缺的。
- **每个 case 必须能失败**。写完 check 后，用 render 的 `--broken` 或手动改一个参数，确认 check 真的报 FAIL——不会失败的检查等于没有检查。
- **一条 plan 断言对应一种历史事故**。case 的 `note` 字段写清楚它防的是什么。

## 已有案例

| case | 防的事故 |
|---|---|
| `subplot_2x2` | subplot 的 `frame` 写成 `"lrtb"`（而非 `["af","WSne"]`）时，四个面板变成无刻度的空框，**PyGMT 不抛异常、文件正常生成**。只有对账"每个面板至少 4 个数字标注"才能发现。 |

## 运行

```bash
cd cases/subplot_2x2
python render.py && python check.py          # 应 PASS
python render.py --broken && python check.py # 应 FAIL
```

环境：`conda activate gmt`（GMT 6.7.0 + Python 3.12 + PyGMT 0.19 + PyMuPDF）。