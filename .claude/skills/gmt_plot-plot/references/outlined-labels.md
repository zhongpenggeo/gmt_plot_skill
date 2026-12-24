# 带描边的地名标签（white text + dark outline）

适用：底图很花（地形、卫星影像、密集等值线）时，白色大字地名需要一圈深色
描边才可读。GMT 的 `fig.text` 只能给文字加**矩形底框**，不能分别设置字形
填充色和描边色；PyMuPDF 的文字 API 也不能同时设 fill/stroke。可靠做法是：

1. 在主图之外新建一个**只含标签**的透明/白底 PDF；
2. 用 8 个深色偏移副本 + 1 个白色副本模拟描边；
3. 用 Ghostscript 把这个 overlay 的文字**转成矢量路径**（`-dNoOutputFonts`）；
4. 把 overlay 叠加到主 PDF 上。

只 flatten 标签 overlay，主图的轴注记、图例文字仍保持可选中、可被
measure 读取。

```python
import pathlib
import pymupdf
import subprocess

PT_CM = 72 / 2.54


def make_outlined_label_overlay(path, page_w, page_h, labels, font_pt=18,
                                halo=0.22):
    """labels: [(text, x_pt, y_pt, color), ...]，坐标原点在页面左上。"""
    doc = pymupdf.open()
    page = doc.new_page(width=page_w * PT_CM, height=page_h * PT_CM)
    for text, cx, cy, color in labels:
        width = pymupdf.get_text_length(text, fontname="hebo",
                                        fontsize=font_pt)
        x = cx - width / 2
        y = cy + 0.381 * font_pt            # baseline
        for dx, dy in ((-halo, 0), (halo, 0), (0, -halo), (0, halo),
                       (-halo, -halo), (-halo, halo), (halo, -halo),
                       (halo, halo)):
            page.insert_text((x + dx, y + dy), text, fontsize=font_pt,
                             fontname="hebo", color=(0.13, 0.13, 0.13))
        page.insert_text((x, y), text, fontsize=font_pt,
                         fontname="hebo", color=color)
    raw = path.with_name(path.stem + "_raw.pdf")
    doc.save(raw)
    doc.close()
    subprocess.run(
        ["gs", "-q", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite",
         "-dNoOutputFonts", "-dCompatibilityLevel=1.7",
         f"-sOutputFile={path}", str(raw)],
        check=True,
    )
    raw.unlink(missing_ok=True)


# 主图已保存为 out_raw.pdf，标签坐标用页面 pt（左上原点）
make_outlined_label_overlay(WORK / "labels_flat.pdf", PAGE_W, PAGE_H, [
    ("SOUTH AMERICA", 4.2 * PT_CM, 4.8 * PT_CM, (1, 1, 1)),
    ("AFRICA", 7.6 * PT_CM, 4.1 * PT_CM, (1, 1, 1)),
])
base = pymupdf.open(HERE / "out_raw.pdf")
overlay = pymupdf.open(WORK / "labels_flat.pdf")
base[0].show_pdf_page(base[0].rect, overlay, 0)
base.save(HERE / "out.pdf", garbage=4, deflate=True)
base.close()
overlay.close()
```

## 坐标换算

PyMuPDF 的页面坐标原点在**左上、y 向下**；GMT 的页面坐标原点在**左下、
y 向上**。如果标签位置由经纬度给出：

```python
x_cm = LLX + (lon - LON_W) / (LON_E - LON_W) * FRAME_W
y_cm = LLY + mercator_y(lat_frac) * FRAME_H
x_pt = x_cm * PT_CM
y_pt = (PAGE_H - y_cm) * PT_CM
```

投影不是线性时（Mercator、斜 Mercator），先做投影/反投影，再按
投影后坐标落在图框内的比例换算；不要直接拿纬度当 y。

## 注意事项

- **标签不会出现在 `steps/` 里**：overlay 是最终 PDF 叠加层，measure 的
  逐层差分看不到它。视觉检查必须单独确认：位置、字号、描边宽度、是否压住
  海岸线/图例。
- **T1/T2 看不到这些字**：文字已转成路径，不是 PDF text span。字号和重叠
  只能人工核对；`figure.font_sizes` 里仍应记录标签字号，便于计划/验收一致。
- Ghostscript 必须在 PATH 上；`-dNoOutputFonts` 是转路径的关键，去掉它
  overlay 仍会带字体，叠到主图上可能被替换字体。
- 只 flatten 标签 overlay。不要对整个主图跑 `-dNoOutputFonts`，否则所有轴
  注记都会变成路径，measure 的 T1/T2/G4 会全部失效。
- `fontname="hebo"` 是 Helvetica-Bold；`get_text_length` 和 `insert_text`
  必须用同一个字体名，否则居中会偏。
- 描边宽度用 `halo`（pt）控制；0.15–0.3pt 适合 14–20pt 的字。太大像黑边，
  太小在复杂底图上仍糊。
- 叠放顺序：先主图，再 overlay；overlay 页面尺寸必须和主图一致，否则
  `show_pdf_page` 会缩放。
- 如果只需白字不要描边，直接 `fig.text(..., font="...", fill="white")`
  即可，不必走 overlay。