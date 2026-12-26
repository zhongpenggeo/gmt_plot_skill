#!/usr/bin/env python3
"""Build one cheap visual inspection packet for a rendered figure.

    python visual_inspect.py --workdir . --write-visual-scaffold

Writes, under ``build/inspect/``:

    overview.png                30 dpi whole-page first look (reused if present)
    contact.png                 checkpoint contact sheet (reused if present)
    crop_<visual-id>.png        local crops for visual checkoff items
    defect_<n>_<name>.png       existing defect diff images, if any
    summary.md                  one-page review sheet and exact next command
    ../visual_check.pending.json  manual checkoff scaffold (never PASS)

The machine checks remain in ``defects.json``.  A plain run only scaffolds the
pending list; ``--approve <ID> --evidence '<what you saw>'`` is the supported way
to close one id (it writes PASS + reviewed files into ``visual_check.json`` and
regenerates the markdown summary).  Nothing is approved without an explicit id
and a concrete evidence string.
"""
import argparse
import datetime as _dt
import hashlib
import importlib.util
import json
import pathlib
import shutil
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from visual_contract import build_contract  # noqa: E402

PT_CM = 72.0 / 2.54


def load_json(path):
    return json.loads(pathlib.Path(path).read_text())


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def rel(path, wd):
    if path is None:
        return ""
    path = pathlib.Path(path)
    try:
        return str(path.resolve().relative_to(pathlib.Path(wd).resolve()))
    except ValueError:
        return str(path.resolve())


def safe_name(value):
    return "".join(c if c.isalnum() or c in "-_." else "_"
                   for c in str(value)).strip("_") or "item"


def _load_renderer():
    path = SCRIPT_DIR.parents[1] / "gmt_plot-plot" / "scripts" / "render_figure.py"
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location("inspect_renderer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _copy_or_render_overview(pdf, preview, inspect_dir):
    target = inspect_dir / "overview.png"
    source = preview / "lowres" / "final.png"
    if source.exists():
        shutil.copy2(source, target)
        return target, source
    if pdf and pdf.exists():
        try:
            import pymupdf  # type: ignore
            doc = pymupdf.open(str(pdf))
            pix = doc[0].get_pixmap(dpi=30, alpha=False)
            pix.save(str(target))
            return target, pdf
        except Exception as exc:  # noqa: BLE001 - inspection is best effort
            print(f"  [warn] overview: {exc}", file=sys.stderr)
    return None, None


def _contact_sheet(images, out):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] contact sheet: {exc}", file=sys.stderr)
        return None
    if not images:
        return None
    thumb_w, gap, label_h = 420, 14, 22
    try:
        font = ImageFont.load_default(size=14)
    except TypeError:
        font = ImageFont.load_default()
    thumbs = []
    for label, image in images:
        scale = thumb_w / max(image.width, 1)
        thumbs.append((label, image.resize(
            (thumb_w, max(1, round(image.height * scale))))))
    cols = min(3, len(thumbs))
    rows = (len(thumbs) + cols - 1) // cols
    cell_h = max(image.height for _, image in thumbs) + label_h
    sheet = Image.new("RGB", (gap + cols * (thumb_w + gap),
                              gap + rows * (cell_h + gap)), "white")
    draw = ImageDraw.Draw(sheet)
    for index, (label, image) in enumerate(thumbs):
        row, col = divmod(index, cols)
        x = gap + col * (thumb_w + gap)
        y = gap + row * (cell_h + gap)
        draw.text((x + 2, y + 2), label, fill="black", font=font)
        sheet.paste(image, (x, y + label_h))
    sheet.save(out)
    return out


def _copy_or_build_contact(pdf, preview, inspect_dir, overview):
    target = inspect_dir / "contact.png"
    source = preview / "contact.png"
    if source.exists():
        shutil.copy2(source, target)
        return target
    images = []
    try:
        from PIL import Image
        import pymupdf  # type: ignore
        index_path = preview / "index.json"
        if index_path.exists():
            index = load_json(index_path)
            for entry in (index.get("steps") or [])[:12]:
                image_path = preview / str(entry.get("png") or "")
                if image_path.exists():
                    images.append((f"{entry.get('index')} {entry.get('id', '')}",
                                   Image.open(image_path).convert("RGB")))
        if not images and overview and overview.exists():
            images.append(("final", Image.open(overview).convert("RGB")))
        if not images and pdf and pdf.exists():
            doc = pymupdf.open(str(pdf))
            pix = doc[0].get_pixmap(dpi=45, alpha=False)
            images.append(("final", Image.frombytes(
                "RGB", (pix.width, pix.height), pix.samples)))
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] contact inputs: {exc}", file=sys.stderr)
    return _contact_sheet(images, target)


def _target_element(plan, item_id):
    """Best-effort target element for a visual acceptance item."""
    if not item_id:
        return None
    by_id = {str(item.get("id")): item for item in plan.get("acceptance") or []
             if isinstance(item, dict) and item.get("id")}
    acceptance = by_id.get(str(item_id)) or {}
    check = acceptance.get("check") or {}
    candidates = []
    if isinstance(check, dict):
        for key in ("element", "a", "b", "target"):
            if check.get(key):
                candidates.append(str(check[key]))
        value = check.get("elements") or check.get("targets")
        if isinstance(value, list):
            candidates.extend(str(v) for v in value)
    element_ids = {str(el.get("id")) for el in plan.get("elements") or []
                   if isinstance(el, dict) and el.get("id")}
    for candidate in candidates:
        if candidate in element_ids:
            return candidate
    return None


def _crop_boxes(plan, pdf):
    """Return (content_bbox_page_cm, element_bboxes_page_cm, page_h_cm)."""
    renderer = _load_renderer()
    try:
        import pymupdf  # type: ignore
        page = pymupdf.open(str(pdf))[0]
        page_w, page_h = page.rect.width / PT_CM, page.rect.height / PT_CM
    except Exception:  # noqa: BLE001
        return None, {}, None
    if renderer is None:
        pad_x, pad_y = page_w * 0.06, page_h * 0.06
        return (pad_x, pad_y, page_w - pad_x, page_h - pad_y), {}, page_h
    frame = (plan.get("map") or {}).get("frame_cm")
    if not (isinstance(frame, (list, tuple)) and len(frame) == 2
            and all(isinstance(v, (int, float)) and v > 0 for v in frame)):
        pad_x, pad_y = page_w * 0.06, page_h * 0.06
        return (pad_x, pad_y, page_w - pad_x, page_h - pad_y), {}, page_h
    fw, fh = float(frame[0]), float(frame[1])
    try:
        extent = renderer.layout_extent(plan.get("layout") or {}, fw, fh)
        _media, shift, _page, _content = renderer.page_layout(plan, fw, fh, extent)
        x0, y0, x1, y1 = renderer.content_bbox(plan, fw, fh, extent)
        pad = 0.25
        content = (x0 + shift[0] - pad, y0 + shift[1] - pad,
                   x1 + shift[0] + pad, y1 + shift[1] + pad)
        elements = {}
        layout_w, layout_h = renderer.layout_extent(
            plan.get("layout") or {}, fw, fh) or (fw, fh)
        panels = (plan.get("layout") or {}).get("panels") or {}
        rows, cols = panels.get("rows"), panels.get("cols")
        gap = panels.get("gap_cm", 0.0)
        if isinstance(gap, (int, float)):
            gx = gy = float(gap)
        else:
            gx, gy = float(gap[0]), float(gap[1])
        for element in plan.get("elements") or []:
            if not (isinstance(element, dict) and element.get("on", True)
                    and element.get("anchor") and element.get("size_cm")):
                continue
            bw, bh = ((layout_w, layout_h) if element.get("shared")
                      else (fw, fh))
            ex0, ey0, ex1, ey1 = renderer.element_bbox(element, bw, bh)
            index = element.get("panel")
            if (not element.get("shared") and isinstance(index, int)
                    and isinstance(rows, int) and isinstance(cols, int)
                    and 1 <= index <= rows * cols):
                dx, dy = renderer.panel_offset(
                    index - 1, rows, cols, fw, fh, gx, gy)
                ex0, ey0, ex1, ey1 = ex0 + dx, ey0 + dy, ex1 + dx, ey1 + dy
            elements[str(element.get("id"))] = (
                ex0 + shift[0] - pad, ey0 + shift[1] - pad,
                ex1 + shift[0] + pad, ey1 + shift[1] + pad)
        return content, elements, page_h
    except Exception:  # noqa: BLE001 - fall back to a page crop
        pad_x, pad_y = page_w * 0.06, page_h * 0.06
        return (pad_x, pad_y, page_w - pad_x, page_h - pad_y), {}, page_h


def _crop_pdf(pdf, box, out, page_h, dpi=90):
    try:
        import pymupdf  # type: ignore
        page = pymupdf.open(str(pdf))[0]
        x0, y0, x1, y1 = box
        clip = pymupdf.Rect(
            x0 * PT_CM,
            max(0.0, page_h - y1) * PT_CM,
            x1 * PT_CM,
            min(page_h, page_h - y0) * PT_CM,
        )
        clip.normalize()
        if clip.is_empty:
            return None
        pix = page.get_pixmap(dpi=dpi, clip=clip, alpha=False)
        pix.save(str(out))
        return out
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] crop {out.name}: {exc}", file=sys.stderr)
        return None


def _copy_diffs(defects, build, inspect_dir, wd, limit=8):
    copied = []
    for index, defect in enumerate(defects.get("defects") or []):
        if len(copied) >= limit:
            break
        raw = defect.get("diff")
        if not raw:
            continue
        source = pathlib.Path(str(raw))
        if not source.is_absolute():
            source = build / source
        if not source.exists():
            continue
        name = f"defect_{index + 1:02d}_{safe_name(source.stem)}.png"
        target = inspect_dir / name
        shutil.copy2(source, target)
        copied.append({
            "severity": defect.get("severity"),
            "rule": defect.get("rule"),
            "element": defect.get("element"),
            "message": defect.get("message"),
            "source": rel(source, wd),
            "artifact": rel(target, wd),
        })
    return copied


def _domain_summary(defects):
    domain = defects.get("data_domain") or {}
    warnings = domain.get("warnings") or []
    layers = domain.get("layers") or []
    return {
        "layers": len(layers),
        "checked": sum(1 for layer in layers
                       if layer.get("status") == "checked"),
        "unverified": sum(1 for layer in layers
                          if layer.get("status") == "unverified"),
        "warnings": warnings,
    }


def _log_summary(defects):
    audit = defects.get("log_audit") or {}
    coverage = defects.get("coverage") or []
    coverage_status = next((entry.get("status") for entry in coverage
                            if entry.get("kind") == "RENDER_LOG"), "missing")
    return {
        "coverage": coverage_status,
        "summary": audit.get("summary") or {},
        "command_compare": audit.get("command_compare"),
    }


def _semantic_summary(defects):
    audit = defects.get("semantic_audit") or {}
    return {
        "summary": audit.get("summary") or {},
        "coverage": audit.get("coverage") or [],
    }


def _machine_evidence_for_item(item, plan, defects):
    """Bind existing machine signals to one visual checkoff item."""
    item_id = str(item["id"])
    target = _target_element(plan, item_id)
    ids = {item_id}
    if target:
        ids.add(str(target))
    evidence = []
    for defect in defects.get("defects") or []:
        if not isinstance(defect, dict):
            continue
        element = str(defect.get("element") or "")
        acceptance = {str(value) for value in defect.get("acceptance") or []}
        if element not in ids and not (acceptance & ids):
            continue
        evidence.append(
            f"{defect.get('severity', '?')} {defect.get('rule', '?')} "
            f"{element or '(global)'}: {defect.get('message', '')}")
    wanted_kinds = set(item.get("coverage_kinds") or [])
    for cov in defects.get("coverage") or []:
        if not isinstance(cov, dict):
            continue
        required = cov.get("requires_visual")
        required_ids = ({str(v) for v in required}
                        if isinstance(required, (list, tuple)) else {str(required)})
        if cov.get("kind") in wanted_kinds or item_id in required_ids \
                or "all_visual" in required_ids:
            evidence.append(
                f"coverage {cov.get('kind', '?')}: {cov.get('status', '?')}"
                + (f" - {cov.get('reason')}" if cov.get("reason") else ""))
    if not evidence:
        evidence.append("no direct machine defect; the suggested visual artifact is the evidence")
    return list(dict.fromkeys(evidence))[:8]


def _priority_queue(defects, items, machine_defects):
    rows = []
    copies = {(entry.get("rule"), entry.get("element")): entry
              for entry in machine_defects}
    for defect in defects.get("defects") or []:
        if not isinstance(defect, dict):
            continue
        severity = str(defect.get("severity") or "WARN").upper()
        if severity == "FAIL":
            level, priority = "FAIL", 1
        elif defect.get("rule") in {"L2", "L4", "G8", "G9", "G10", "G11", "G12"}:
            level, priority = "WARN(high-value)", 3
        else:
            level, priority = "WARN", 5
        copied = copies.get((defect.get("rule"), defect.get("element"))) or {}
        artifact = copied.get("artifact") or defect.get("diff") or ""
        rows.append({
            "priority": priority,
            "level": level,
            "signal": (f"{defect.get('rule', '?')} "
                       f"{defect.get('element') or '(global)'}: "
                       f"{defect.get('message', '')}"),
            "action": f"open `{artifact}`" if artifact else "inspect summary/PDF",
        })
    for cov in defects.get("coverage") or []:
        if not isinstance(cov, dict):
            continue
        status = str(cov.get("status") or "")
        if status not in {"visual_only", "unverified"}:
            continue
        required = cov.get("requires_visual")
        action = ("close with this checkoff or keep PENDING" if required
                  else "fix the evidence source; if impossible, document this blind spot")
        rows.append({
            "priority": 2,
            "level": status,
            "signal": f"{cov.get('kind', '?')}: {cov.get('reason', 'needs visual evidence')}",
            "action": action,
        })
    for item in items:
        rows.append({
            "priority": 4 if item.get("source") == "acceptance" else 3,
            "level": "visual acceptance" if item.get("source") == "acceptance"
                     else "visual coverage",
            "signal": f"{item['id']}: {item['requirement']}",
            "action": (f"open `{item.get('suggested_crop')}`"
                       if item.get("suggested_crop") else "open overview/PDF"),
        })
    rows.sort(key=lambda row: (row["priority"], row["signal"]))
    return rows


def _summary_md(path, ctx):
    priority = ctx["priority"]
    lines = [
        "# Visual inspection packet",
        "",
        f"- plan: `{ctx['plan']}`",
        f"- final PDF: `{ctx['pdf']}`",
        f"- machine gate: {ctx['fail']} FAIL, {ctx['warn']} WARN",
        f"- overview: `{ctx['overview']}`",
        f"- contact sheet: `{ctx['contact']}`",
        "",
        "## Priority queue (start at the top)",
        "",
    ]
    if priority:
        lines += ["| # | level | signal | action |", "|---|---|---|---|"]
        for index, row in enumerate(priority, 1):
            signal = str(row["signal"]).replace("|", "\\|")
            action = str(row["action"]).replace("|", "\\|")
            lines.append(f"| {index} | {row['level']} | {signal} | {action} |")
    else:
        lines.append("No fail/warn/visual signal needs attention.")

    lines += [
        "",
        "## Machine signals",
        "",
        f"- render log: {ctx['log']['coverage']}; command compare: "
        f"{ctx['log']['command_compare'] or 'n/a'}",
        f"- data domain: {ctx['domain']['checked']} checked, "
        f"{ctx['domain']['unverified']} unverified, "
        f"{len(ctx['domain']['warnings'])} warning(s)",
        f"- semantic audit: {ctx['semantic']['summary'].get('colorbars', 0)} colourbar, "
        f"{ctx['semantic']['summary'].get('legends', 0)} legend, "
        f"{ctx['semantic']['summary'].get('scalebars', 0)} scalebar; "
        f"{len(ctx['semantic']['coverage'])} coverage item(s)",
    ]
    for warning in ctx["domain"]["warnings"]:
        lines.append(f"  - G8 {warning.get('layer')}: {warning.get('message')}")
    for defect in ctx["machine_defects"]:
        where = f" -> `{defect['artifact']}`" if defect.get("artifact") else ""
        lines.append(
            f"- {defect.get('severity')} {defect.get('rule')} "
            f"{defect.get('element') or ''}: {defect.get('message')}{where}")

    lines += ["", "## Visual checkoff (not decided)", ""]
    if not ctx["items"]:
        lines.append("No visual acceptance/coverage item requires checkoff.")
    else:
        for item in ctx["items"]:
            crop = f"`{item['suggested_crop']}`" if item["suggested_crop"] else "-"
            lines += [
                f"### {item['id']} ({item['source']})",
                "",
                f"- requirement: {item['requirement']}",
                f"- suggested artifact: {crop}",
                "- required observations:",
            ]
            for observation in item.get("required_observations") or []:
                lines.append(f"  - {observation}")
            lines.append("- machine evidence:")
            for evidence in item.get("machine_evidence") or []:
                lines.append(f"  - {evidence}")
            lines.append("")
        lines += [
            "Only mark PASS after opening the overview/crop and evidence that",
            "the requirement is visibly true.  Record what you saw in `evidence`;",
            "also list every opened file in `reviewed_artifacts`.  Coverage items",
            "additionally need an existing `artifact` path.",
        ]

    lines += [
        "",
        "## Next command",
        "",
        "```bash",
        "# one PASS row per id; reviewed_artifacts defaults to its crop",
        "python3 .claude/skills/gmt_plot-pipeline/scripts/visual_inspect.py \\",
        "  --workdir . --approve <ID> --evidence '<what you actually saw>'",
        "python3 .claude/skills/gmt_plot-pipeline/scripts/closeout.py --workdir .",
        "```",
        "",
        "Do not bulk-replace PENDING with PASS.  A pending row is an unverified",
        "claim, not a machine pass.  The contact sheet is an index only; do not",
        "open every frame when the priority queue points at a smaller crop.",
        "",
    ]
    path.write_text("\n".join(lines))


def _approve(args, wd, build, final, final_rel, pdf_hash, pending_items,
             overview):
    """Write one PASS row per id into visual_check.json (+ a summary md)."""
    evidence = (args.evidence or "").strip()
    if not evidence:
        print("approve: --evidence is required (what you actually saw)",
              file=sys.stderr)
        return 2
    if not final.exists():
        print(f"approve: final PDF missing ({final})", file=sys.stderr)
        return 1
    by_id = {str(item["id"]): item for item in pending_items}
    unknown = [i for i in args.approve if i not in by_id]
    if unknown:
        print("approve: unknown visual id(s): " + ", ".join(unknown),
              file=sys.stderr)
        print("  valid ids: " + ", ".join(by_id), file=sys.stderr)
        return 2
    visual_path = pathlib.Path(args.visual_json)
    if not visual_path.is_absolute():
        visual_path = wd / visual_path
    data = load_json(visual_path) if visual_path.exists() else {}
    items = [it for it in (data.get("items") or []) if isinstance(it, dict)]
    shared_reviewed = []
    for raw in args.reviewed or []:
        shared_reviewed.extend(x.strip() for x in str(raw).split(",") if x.strip())
    for vid in args.approve:
        row = by_id[vid]
        reviewed = list(shared_reviewed)
        if not reviewed:
            candidates = [row.get("suggested_crop"),
                          rel(overview, wd) if overview else ""]
            reviewed = [c for c in candidates
                        if c and (wd / c).is_file()]
        if not reviewed:
            print(f"approve: {vid}: no reviewed artifact is available; "
                  "pass --reviewed <file>", file=sys.stderr)
            return 2
        item = {
            "id": vid,
            "status": "PASS",
            "evidence": evidence,
            "artifact": args.artifact or row.get("artifact") or final_rel,
            "reviewed_artifacts": reviewed,
        }
        items = [it for it in items if str(it.get("id")) != vid] + [item]
    visual_path.write_text(json.dumps(
        {"pdf_sha256": pdf_hash, "items": items},
        ensure_ascii=False, indent=2) + "\n")

    # visual_check.md is the human-readable summary of the same record.
    md = ["# 视觉自检摘要", "",
          f"- PDF: `{final_rel}`", f"- pdf_sha256: `{pdf_hash}`", ""]
    for it in items:
        md.append(f"- **{it.get('id')}** {it.get('status')}: "
                  f"{it.get('evidence', '')}")
        reviewed = it.get("reviewed_artifacts") or []
        if reviewed:
            md.append("  - 查看过: " + ", ".join(f"`{r}`" for r in reviewed))
    (build / "visual_check.md").write_text("\n".join(md) + "\n")

    approved = {str(it.get("id")) for it in items
                if str(it.get("status", "")).upper() == "PASS"}
    remaining = [str(row["id"]) for row in pending_items
                 if str(row["id"]) not in approved]
    print(f"approve: {', '.join(args.approve)} -> PASS; "
          f"json={rel(visual_path, wd)} md={rel(build / 'visual_check.md', wd)}")
    print("approve: remaining PENDING: "
          + (", ".join(remaining) if remaining else "none"))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workdir", default=".")
    ap.add_argument("--plan", default="plan.json")
    ap.add_argument("--manifest", default="build/manifest.json")
    ap.add_argument("--defects", default=None,
                    help="default: build/defects.json, then defects.json")
    ap.add_argument("--final", default=None,
                    help="default: manifest.final, then build/out.pdf")
    ap.add_argument("--write-visual-scaffold", action="store_true",
                    help="write build/visual_check.pending.json (recommended)")
    ap.add_argument("--approve", action="append", default=[], metavar="ID",
                    help="close one visual id as PASS (repeatable; needs --evidence)")
    ap.add_argument("--evidence", default="",
                    help="concrete observation for --approve")
    ap.add_argument("--reviewed", action="append", default=[], metavar="PATH",
                    help="file actually opened (repeatable or comma-separated)")
    ap.add_argument("--artifact", default="",
                    help="artifact for a coverage-blind id (default: final PDF)")
    ap.add_argument("--visual-json", default="build/visual_check.json")
    args = ap.parse_args()

    wd = pathlib.Path(args.workdir).resolve()
    plan_path = wd / args.plan
    manifest_path = wd / args.manifest
    build = wd / "build"
    defect_path = pathlib.Path(args.defects) if args.defects else build / "defects.json"
    if not defect_path.is_absolute():
        defect_path = wd / defect_path
    legacy = wd / "defects.json"
    if not defect_path.exists() and not args.defects and legacy.exists():
        defect_path = legacy

    plan = load_json(plan_path) if plan_path.exists() else {}
    manifest = load_json(manifest_path) if manifest_path.exists() else {}
    defects = load_json(defect_path) if defect_path.exists() else {}
    final = pathlib.Path(args.final) if args.final else None
    if final is None:
        raw_final = manifest.get("final")
        final = pathlib.Path(raw_final) if raw_final else build / "out.pdf"
    if not final.is_absolute():
        final = wd / final
    if not final.exists():
        fallback = build / "out.pdf"
        final = fallback if fallback.exists() else final

    inspect_dir = build / "inspect"
    inspect_dir.mkdir(parents=True, exist_ok=True)
    preview = build / "preview"

    overview, overview_source = _copy_or_render_overview(final, preview, inspect_dir)
    contact = _copy_or_build_contact(final, preview, inspect_dir, overview)
    content_box, element_boxes, page_h = _crop_boxes(plan, final)
    machine_defects = _copy_diffs(defects, build, inspect_dir, wd)

    contract = build_contract(plan, defects)
    final_rel = rel(final, wd) if final.exists() else ""
    pdf_hash = sha256(final) if final.exists() else ""
    pending_items = []
    crop_count = 0
    crop_by_bbox = {}
    for item in contract["items"]:
        item_id = str(item["id"])
        crop = None
        target = _target_element(plan, item_id)
        box = element_boxes.get(target) if target else None
        if box is None:
            box = content_box
        bbox_key = (tuple(round(float(v), 2) for v in box)
                    if box else None)
        if bbox_key and bbox_key in crop_by_bbox:
            crop = crop_by_bbox[bbox_key]
        elif final.exists() and box and crop_count < 10:
            out = inspect_dir / f"crop_{safe_name(item_id)}.png"
            crop = _crop_pdf(final, box, out, page_h, dpi=90)
            if crop:
                crop_by_bbox[bbox_key] = crop
                crop_count += 1
        if crop is None and overview:
            crop = overview
        pending_item = {
            "id": item_id,
            "source": item["source"],
            "requirement": item["requirement"],
            "coverage_kinds": item["coverage_kinds"],
            "required_observations": item.get("required_observations") or [],
            "machine_evidence": _machine_evidence_for_item(item, plan, defects),
            "suggested_crop": rel(crop, wd) if crop else "",
            "reviewed_artifacts": [],
            "reviewed": False,
            "status": "PENDING",
            "evidence": "",
            "artifact": final_rel,
        }
        pending_items.append(pending_item)

    priority = _priority_queue(defects, pending_items, machine_defects)
    pending = {
        "pdf_sha256": pdf_hash,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "instruction": ("Work down priority[], set PASS/FAIL, write concrete "
                        "evidence, and list every opened file in reviewed_artifacts."),
        "semantic": _semantic_summary(defects),
        "priority": priority,
        "items": pending_items,
    }
    pending_path = build / "visual_check.pending.json"
    pending_path.write_text(json.dumps(pending, ensure_ascii=False, indent=2))

    if args.approve:
        code = _approve(args, wd, build, final, final_rel, pdf_hash,
                        pending_items, overview)
        if code:
            return code

    summary_path = inspect_dir / "summary.md"
    _summary_md(summary_path, {
        "plan": rel(plan_path, wd) if plan_path.exists() else "(missing)",
        "pdf": final_rel or "(missing)",
        "fail": int(defects.get("fail") or 0),
        "warn": int(defects.get("warn") or 0),
        "overview": rel(overview, wd) if overview else "(unavailable)",
        "contact": rel(contact, wd) if contact else "(unavailable)",
        "log": _log_summary(defects),
        "domain": _domain_summary(defects),
        "semantic": _semantic_summary(defects),
        "machine_defects": machine_defects,
        "priority": priority,
        "items": pending_items,
    })

    print(f"inspect: overview={rel(overview, wd) if overview else '-'} "
          f"crops={crop_count} defects={len(machine_defects)}")
    print(f"inspect: pending={rel(pending_path, wd)} "
          f"({len(pending_items)} visual item(s))")
    print(f"inspect: summary={rel(summary_path, wd)}")
    if not final.exists():
        print(f"inspect: final PDF missing ({final})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
