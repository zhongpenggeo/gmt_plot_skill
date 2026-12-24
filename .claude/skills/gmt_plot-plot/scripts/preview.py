#!/usr/bin/env python3
"""Rasterise build/steps/*.pdf into one contact sheet and per-step diffs.

    python preview.py --manifest build/manifest.json [--outdir build/preview]
                      [--dpi 110] [--dpi-low 30] [--cols 3]

Writes:
    preview/step_NN_<id>.png    cumulative snapshot, exactly as rendered
    preview/diff_NN_<id>.png    previous step faded grey, ink added by this
                                step in red, ink removed in blue
    preview/contact.png         every step tiled, labelled NN id (kind)
    preview/lowres/contact.png  the same sheet at --dpi-low (default 30)
    preview/lowres/final.png    final figure at --dpi-low
    preview/index.json          step file -> png/diff map (measure.py reads it)

30 dpi is enough for the first self-check: overall layout, colour balance,
empty corners and elements falling off the page.  It is *not* enough to judge
text, hairlines or tick collisions -- an 8 pt glyph is ~3 px tall at 30 dpi.
Use the 110 dpi step/diff images (or a 60-80 dpi crop) for those.

Every snapshot is saved with crop=False on the same PS_MEDIA, so the pages are
byte-for-byte the same size and the diff is pixel-aligned without registration.
This reads the PDFs only; it never calls GMT.

The point is the adjustment loop: defects.json points at diff_NN_<id>.png, and
one look shows exactly what that module added, instead of comparing N PDFs.
"""
import argparse
import json
import pathlib
import sys

import pymupdf
from PIL import Image, ImageChops, ImageDraw, ImageFont

THUMB_W = 480          # contact sheet tile width, px
LOW_THUMB_W = 240      # same sheet on the low-resolution self-check pass
GAP = 18               # contact sheet gap, px
LABEL_H = 24           # label strip above each tile, px
INK_DELTA = 16         # grey-level change that counts as new/removed ink


def safe_name(value):
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in str(value))


def render_page(path, dpi):
    doc = pymupdf.open(path)
    if not doc:
        raise ValueError(f"empty PDF: {path}")
    pix = doc[0].get_pixmap(dpi=dpi, alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def diff_images(prev, cur):
    """Faded previous step + this step's additions in red (removals in blue)."""
    prev_g = prev.convert("L")
    cur_g = cur.convert("L")
    out = prev_g.point(lambda v: 255 - (255 - v) // 4).convert("RGB")

    added = ImageChops.subtract(prev_g, cur_g).point(
        lambda v: 255 if v > INK_DELTA else 0)
    removed = ImageChops.subtract(cur_g, prev_g).point(
        lambda v: 255 if v > INK_DELTA else 0)
    out.paste((220, 30, 30), mask=added)
    out.paste((40, 70, 220), mask=removed)
    return out


def load_font():
    try:
        return ImageFont.load_default(size=16)
    except TypeError:          # Pillow < 10.1 has no size argument
        return ImageFont.load_default()


def contact_sheet(items, cols, thumb_w=THUMB_W):
    """items: [(label, PIL image)] -> single labelled grid."""
    font = load_font()
    tiles = []
    for label, im in items:
        scale = thumb_w / im.width
        thumb = im.resize((thumb_w, max(1, round(im.height * scale))))
        tiles.append((label, thumb))

    cell_w = thumb_w
    cell_h = max(t.height for _, t in tiles) + LABEL_H
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (GAP + cols * (cell_w + GAP),
                              GAP + rows * (cell_h + GAP)), "white")
    draw = ImageDraw.Draw(sheet)
    for i, (label, thumb) in enumerate(tiles):
        r, c = divmod(i, cols)
        x = GAP + c * (cell_w + GAP)
        y = GAP + r * (cell_h + GAP)
        draw.text((x + 2, y + 3), label, fill="black", font=font)
        sheet.paste(thumb, (x, y + LABEL_H))
    return sheet


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="build/manifest.json")
    ap.add_argument("--outdir", default=None,
                    help="default: <manifest dir>/preview")
    ap.add_argument("--dpi", type=int, default=110)
    ap.add_argument("--dpi-low", type=int, default=30,
                    help="resolution of the low-res self-check sheet; 0 disables")
    ap.add_argument("--cols", type=int, default=3)
    args = ap.parse_args()

    manifest_path = pathlib.Path(args.manifest)
    build = manifest_path.parent
    manifest = json.loads(manifest_path.read_text())
    steps = manifest.get("steps") or []
    if not steps:
        raise SystemExit(f"{manifest_path}: no steps to preview")

    outdir = pathlib.Path(args.outdir) if args.outdir else build / "preview"
    outdir.mkdir(parents=True, exist_ok=True)

    entries, tiles = [], []
    prev = None
    for pos, step in enumerate(steps, 1):
        index = step.get("index", pos)
        sid = step.get("id", f"step{index}")
        kind = step.get("kind", "?")
        pdf = build / "steps" / step["file"]
        if not pdf.exists():
            raise SystemExit(f"missing step PDF: {pdf}")
        cur = render_page(pdf, args.dpi)
        if prev is not None and prev.size != cur.size:
            # Should not happen: all steps share PS_MEDIA.  Warn and skip the
            # diff rather than align by guesswork.
            print(f"  [skip diff] {step['file']} page size differs from previous",
                  file=sys.stderr)
            diff = None
        elif prev is None:
            # Everything on step 1 is new; diff against a blank page.
            diff = diff_images(Image.new("RGB", cur.size, "white"), cur)
        else:
            diff = diff_images(prev, cur)

        base = f"{index:02d}_{safe_name(sid)}"
        png_name, diff_name = f"step_{base}.png", f"diff_{base}.png"
        cur.save(outdir / png_name)
        if diff is not None:
            diff.save(outdir / diff_name)
        tiles.append((f"{index:02d} {sid} ({kind})", cur))
        entries.append({"index": index, "id": sid,
                        "kind": kind, "file": step["file"],
                        "png": png_name,
                        "diff": diff_name if diff is not None else None})
        prev = cur

    contact = contact_sheet(tiles, max(1, args.cols))
    contact.save(outdir / "contact.png")

    index = {"contact": "contact.png", "steps": entries}
    if args.dpi_low > 0:
        # First-look self-check only: layout, colour and clipping are visible;
        # text is not.  Rendering at 30 dpi keeps the image small enough to
        # read in one view instead of paging through full-size snapshots.
        lowdir = outdir / "lowres"
        lowdir.mkdir(parents=True, exist_ok=True)
        low_tiles, final_low = [], None
        for pos, step in enumerate(steps, 1):
            index_no = step.get("index", pos)
            sid = step.get("id", f"step{index_no}")
            kind = step.get("kind", "?")
            im = render_page(build / "steps" / step["file"], args.dpi_low)
            low_tiles.append((f"{index_no:02d} {sid} ({kind})", im))
            final_low = im
        # The deliverable may be cropped differently from the last snapshot
        # (auto-page 3D crops to ink), so preview the actual final PDF.
        final_pdf = manifest.get("final")
        if final_pdf:
            fp = pathlib.Path(final_pdf)
            if not fp.is_absolute():
                fp = build.parent / fp
            if fp.exists():
                final_low = render_page(fp, args.dpi_low)
        low_contact = contact_sheet(low_tiles, max(1, args.cols), LOW_THUMB_W)
        low_contact.save(lowdir / "contact.png")
        if final_low is not None:
            final_low.save(lowdir / "final.png")
        index["lowres"] = {
            "dpi": args.dpi_low,
            "contact": "lowres/contact.png",
            "final": "lowres/final.png" if final_low is not None else None,
            "use": "整体版式/配色/遮挡/出界；文字与线型细节看 step/diff 或 60-80dpi 裁剪",
        }
        print(f"lowres: {args.dpi_low} dpi -> {lowdir / 'contact.png'}")

    (outdir / "index.json").write_text(json.dumps(
        index, ensure_ascii=False, indent=2))
    print(f"preview: {len(entries)} steps -> {outdir / 'contact.png'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())