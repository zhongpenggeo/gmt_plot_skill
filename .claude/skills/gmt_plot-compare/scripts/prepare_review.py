#!/usr/bin/env python3
"""Prepare the optional final-review packet (no model call).

The deterministic part of the review stage: render the final PDF to a PNG the
reviewer can actually look at, and collect everything the reviewer needs into
one markdown packet:

  * the user's original request (if available),
  * a compact plan summary (map, elements, relations, acceptance),
  * the measured defects (so the model does not repeat geometry checks),
  * the exact JSON contract it must write back.

This script never calls a network or a model.  Run it, then point either a
multimodal agent (``agents/final-review.md``) or the legacy API wrapper
``compare_imag.py`` at ``review_packet.md``.

Usage:
    python prepare_review.py --manifest build/manifest.json \
        [--plan plan.json] [--request request.md] [--defects defects.json] \
        [--outdir build/review] [--dpi 150]

Outputs (in --outdir):
    final.png          final PDF rendered to PNG
    review_packet.md   request + plan summary + defects + output contract
    review_meta.json   machine-readable paths for the next step

Exit code 0 on success, 1 on a missing/invalid input.
"""
import argparse
import datetime as _dt
import json
import pathlib
import shutil
import sys

import pymupdf

DIMENSIONS = ["geographic_accuracy", "data_presentation", "annotation_completeness",
              "layout_aesthetics", "requirement_consistency", "technical_quality"]
SEVERITIES = ["fail", "warn", "info"]


def _load(path):
    path = pathlib.Path(path)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"warning: {path} is not valid JSON: {exc}", file=sys.stderr)
        return None


def _find_first(*candidates):
    for c in candidates:
        if c and pathlib.Path(c).exists():
            return pathlib.Path(c).resolve()
    return None


def _cell(value):
    """Escape a value for a one-line markdown table cell."""
    if value is None or value == "":
        return "—"
    if isinstance(value, (dict, list, tuple)):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    text = text.replace("|", "\\|").replace("\n", " ")
    return text if len(text) <= 80 else text[:77] + "..."


def render_final_png(pdf_path, png_path, dpi):
    doc = pymupdf.open(pdf_path)
    if doc.page_count < 1:
        raise ValueError(f"{pdf_path}: PDF has no pages")
    page = doc[0]
    zoom = float(dpi) / 72.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    pix.save(png_path)
    return {"pages": doc.page_count, "width": pix.width, "height": pix.height,
            "dpi": dpi}


def element_note(el):
    kind = el.get("type")
    if kind == "legend":
        items = el.get("items") or []
        texts = [str(i.get("text", "")) for i in items[:4] if i.get("text")]
        more = f" +{len(items) - 4}" if len(items) > 4 else ""
        return f"{len(items)} items: " + ", ".join(texts) + more
    if kind == "colorbar":
        return f"cpt={_cell(el.get('cpt'))}, label={_cell(el.get('label'))}"
    if kind == "scalebar":
        unit = "unit=+u" if el.get("unit") else "unit=off"
        return f"{el.get('length_km', '?')} km, {unit}"
    if kind == "text":
        return _cell(el.get("text"))
    return ""


def plan_summary(plan):
    if not plan:
        return ["**manifest 未登记 plan（遗留产物）**：只能依据用户需求和图面本身审查；"
                "新流程要求手写/模板图也登记 plan.json。", ""]
    fig = plan.get("figure") or {}
    mp = plan.get("map") or {}
    lines = [
        "### 计划摘要",
        "",
        f"- 画幅：{fig.get('width_cm', '?')}cm，media={fig.get('media', 'auto')}，"
        f"基准字号 {fig.get('base_font_pt', '?')}pt",
        f"- 主图：region={_cell(mp.get('region'))}，projection={_cell(mp.get('projection'))}，"
        f"frame_cm={_cell(mp.get('frame_cm'))}，color_layers={mp.get('color_layers', 0)}",
    ]
    layers = plan.get("layers") or []
    if layers:
        lines.append("- 图层：" + "；".join(
            f"{l.get('id', '?')}({l.get('type', '?')})" for l in layers))
    elements = [e for e in (plan.get("elements") or []) if e.get("on", True)]
    if elements:
        lines += ["", "| id | type | anchor | offset_cm | size_cm | 内容 |",
                  "|---|---|---|---|---|---|"]
        for el in elements:
            lines.append(
                f"| {_cell(el.get('id'))} | {_cell(el.get('type'))} | "
                f"{_cell(el.get('anchor'))} | {_cell(el.get('offset_cm'))} | "
                f"{_cell(el.get('size_cm'))} | {element_note(el)} |")
    relations = plan.get("relations") or []
    if relations:
        lines += ["", "| relation | a | b | side | align | gap_cm |",
                  "|---|---|---|---|---|---|"]
        for rel in relations:
            lines.append(
                f"| {_cell(rel.get('id'))} | {_cell(rel.get('a'))} | {_cell(rel.get('b'))} | "
                f"{_cell(rel.get('side'))} | {_cell(rel.get('align'))} | "
                f"{_cell(rel.get('gap_cm'))} |")
    acceptance = plan.get("acceptance") or []
    if acceptance:
        lines += ["", "验收项："]
        for item in acceptance:
            lines.append(f"- {item.get('id', '?')}: {item.get('text', '')} "
                         f"`{json.dumps(item.get('check'), ensure_ascii=False)}`")
    lines.append("")
    return lines


def defects_summary(defects, path):
    if not defects:
        return ["### 已测缺陷", "",
                f"未找到 `{path or 'defects.json'}`。先跑 measure.py；"
                "没有测量结果时不要替模型猜几何问题。", ""]
    items = defects.get("defects") or []
    lines = ["### 已测缺陷（measure.py）",
             "",
             f"- FAIL {defects.get('fail', 0)} / WARN {defects.get('warn', 0)}"
             f"（来源：{path}）"]
    if not items:
        lines.append("- 无：页面、图框、元素锚点、relations、图例内部、字号、文本重叠均通过。")
    else:
        lines.append("")
        for x in items[:60]:
            lines.append(
                f"- [{x.get('severity', '?')}] {x.get('rule', '?')} "
                f"{x.get('element') or ''}: {x.get('message', '')}")
        if len(items) > 60:
            lines.append(f"- ... 其余 {len(items) - 60} 条见 defects.json")
    lines.append("")
    return lines


def packet_text(request_text, plan, defects, defects_path, meta):
    lines = [
        "# GMT 图件独立复核包（可选）",
        "",
        f"生成时间：{meta['generated_at']}",
        "",
        "## 审查边界",
        "",
        ("这份图已经通过确定性检查：页面/图框尺寸、色标与图例锚点、"
         "relations 间隙、图例内部布局、字号、文本重叠、文字压数据区。"
         "**不要重复报告 measure.py 已经判定通过的几何项**；除非图面明显与之矛盾。"
         if defects else
         "尚未提供 measure.py 结果，图件几何未对账。**不要替模型猜几何问题**；"
         "只报告图面上能直接看到的内容/需求/可读性问题。"),
        "",
        "你要审查的是确定性脚本覆盖不了的部分：内容语义、地理/数据表达、"
        "需求一致性、整体可读性与美观。每个问题必须给出图面证据和可执行的修改建议。",
        "",
        "## 用户需求",
        "",
    ]
    if request_text:
        lines += [request_text.strip(), ""]
    else:
        lines += ["（未提供 request.md；按图面与计划推断，并明确标注推断依据。）", ""]
    lines += plan_summary(plan)
    lines += defects_summary(defects, defects_path)
    lines += [
        "## 图件",
        "",
        f"- 最终图：`{meta['final_png']}`（{meta.get('png_width')}x{meta.get('png_height')} px，"
        f"{meta['dpi']} dpi）",
    ]
    if meta.get("contact_png"):
        lines.append(f"- 逐步接触表：`{meta['contact_png']}`（定位问题属于哪一层时看它）")
    else:
        lines.append("- 逐步接触表：未生成（build/preview/contact.png 不存在）")
    lines += [
        "",
        "## 输出契约",
        "",
        f"把结果写到 `{meta['review_json']}`，严格使用下面的 JSON 结构；"
        f"再写一份同内容的可读版 `{meta['review_md']}`。",
        "",
        "```json",
        json.dumps({
            "verdict": "pass|warn|fail",
            "summary": "一句话结论",
            "scores": {k: "1-5" for k in DIMENSIONS},
            "findings": [{
                "id": "R1",
                "severity": "fail|warn|info",
                "dimension": "content|data|annotation|layout|requirement|technical",
                "message": "问题是什么",
                "evidence": "图面/需求中的证据",
                "suggestion": "具体改法（plan 字段或 GMT/PyGMT 参数）",
                "plan_path": "elements[legend_x].offset_cm（可空）",
                "confidence": 0.0,
            }],
        }, ensure_ascii=False, indent=2),
        "```",
        "",
        "严重度约定：",
        "- `fail`：不满足用户明确要求，或内容/数据明显错误，交付前必须处理或由用户明确接受；",
        "- `warn`：明显可改进，但不阻断交付；",
        "- `info`：观察/建议，不需要行动。",
        "",
        "写完后运行校验：",
        "",
        f"`python3 {meta['validator']} {meta['review_json']} "
        f"--out {meta['review_findings']}`",
        "",
        "校验器只检查结构；模型意见始终是**建议**，不是硬门。",
        "",
    ]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Prepare an optional final-review packet")
    ap.add_argument("--manifest", default="build/manifest.json")
    ap.add_argument("--plan", default=None, help="plan.json (default: from manifest)")
    ap.add_argument("--request", default=None, help="user request.md")
    ap.add_argument("--defects", default=None, help="defects.json")
    ap.add_argument("--outdir", default=None, help="default: <manifest dir>/review")
    ap.add_argument("--dpi", type=int, default=150)
    args = ap.parse_args()

    manifest_path = pathlib.Path(args.manifest).resolve()
    manifest = _load(manifest_path)
    if not manifest:
        print(f"error: cannot read manifest {manifest_path}", file=sys.stderr)
        return 1
    build = manifest_path.parent
    final = manifest.get("final")
    if not final:
        print("error: manifest has no 'final' PDF", file=sys.stderr)
        return 1
    final_pdf = pathlib.Path(final)
    if not final_pdf.is_absolute():
        final_pdf = build / final_pdf
    final_pdf = final_pdf.resolve()
    if not final_pdf.exists():
        print(f"error: final PDF not found: {final_pdf}", file=sys.stderr)
        return 1

    plan_path = _find_first(args.plan, manifest.get("plan"))
    plan = _load(plan_path) if plan_path else None
    request_path = _find_first(
        args.request, build.parent / "request.md", (plan_path.parent / "request.md") if plan_path else None,
        pathlib.Path.cwd() / "request.md")
    request_text = request_path.read_text(encoding="utf-8") if request_path else ""
    defects_path = _find_first(
        args.defects, build.parent / "defects.json", build / "defects.json", pathlib.Path.cwd() / "defects.json")
    defects = _load(defects_path) if defects_path else None

    outdir = pathlib.Path(args.outdir).resolve() if args.outdir else build / "review"
    outdir.mkdir(parents=True, exist_ok=True)
    final_png = outdir / "final.png"
    info = render_final_png(final_pdf, final_png, args.dpi)

    contact_src = build / "preview" / "contact.png"
    contact_png = outdir / "contact.png"
    if contact_src.exists():
        shutil.copy2(contact_src, contact_png)
    else:
        contact_png = None

    meta = {
        "generated_at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "manifest": str(manifest_path),
        "final_pdf": str(final_pdf),
        "final_png": str(final_png),
        "contact_png": str(contact_png) if contact_png else None,
        "plan": str(plan_path) if plan_path else None,
        "request": str(request_path) if request_path else None,
        "defects": str(defects_path) if defects_path else None,
        "review_json": str(outdir / "review_model.json"),
        "review_md": str(outdir / "review_model.md"),
        "review_findings": str(outdir / "review_findings.json"),
        "validator": str(pathlib.Path(__file__).with_name("validate_review.py")),
        "dpi": args.dpi,
        "png_width": info["width"],
        "png_height": info["height"],
        "pdf_pages": info["pages"],
    }
    meta_path = outdir / "review_meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")

    packet_path = outdir / "review_packet.md"
    packet_path.write_text(packet_text(request_text, plan, defects, defects_path, meta),
                           encoding="utf-8")

    print(f"review packet: {packet_path}")
    print(f"figure:        {final_png} ({info['width']}x{info['height']} px)")
    if defects_path:
        print(f"defects:       {defects_path}")
    else:
        print("defects:       (none -- run measure.py first if available)")
    print(f"next:          review agents/final-review.md -> {meta['review_json']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
