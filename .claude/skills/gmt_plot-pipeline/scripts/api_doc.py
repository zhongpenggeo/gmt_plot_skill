#!/usr/bin/env python3
"""Print PyGMT signature/docstring without reading package source.

    python api_doc.py pygmt.Figure.grdimage
    python api_doc.py pygmt.Figure.colorbar --section Parameters
    python api_doc.py pygmt.Figure.grdimage --max-chars 0 \
        --out build/proto/api_grdimage.txt

This is the offline-first lookup route.  It reads ``inspect.signature`` and
``inspect.getdoc`` only; it never calls ``inspect.getsource`` or opens files
under ``site-packages``.  Use it before consulting a bundled reference or
reading renderer source.  Record the conclusion in ``build/proto/help_notes.md``
and verify once with a minimal command.
"""
import argparse
import inspect
import pathlib
import re
import sys


def _resolve_pygmt(name):
    import pygmt

    parts = name.split(".")
    if parts and parts[0] == "pygmt":
        parts = parts[1:]
    obj = pygmt
    for part in parts:
        if not part:
            raise AttributeError(name)
        obj = getattr(obj, part)
    return pygmt, obj


def _section(doc, name):
    """Return one NumPy/Sphinx-style docstring section."""
    heading = re.compile(
        rf"(?ms)^{re.escape(name)}\s*\n[-=~]+\s*\n(.*?)(?=^[A-Z][^\n]*\n[-=~]+\s*$|\Z)"
    )
    match = heading.search(doc)
    return match.group(1).strip() if match else ""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("name", help="PyGMT object, e.g. pygmt.Figure.grdimage")
    ap.add_argument("--section", help="print only a docstring section, e.g. Parameters")
    ap.add_argument("--max-chars", type=int, default=6000,
                    help="truncate printed docstring; 0 means no limit")
    ap.add_argument("--out", help="write the selected text to this file")
    args = ap.parse_args()

    try:
        pygmt, obj = _resolve_pygmt(args.name)
    except Exception as exc:  # noqa: BLE001 - show the exact unresolved name
        print(f"api_doc: cannot resolve {args.name!r}: {exc}", file=sys.stderr)
        return 2

    try:
        signature = str(inspect.signature(obj))
    except (TypeError, ValueError):
        signature = "(signature unavailable)"
    doc = inspect.getdoc(obj) or ""
    if args.section:
        doc = _section(doc, args.section)
        if not doc:
            print(f"api_doc: section {args.section!r} not found in {args.name}",
                  file=sys.stderr)
            return 2

    version = getattr(pygmt, "__version__", "unknown")
    header = (
        f"pygmt: {version}\n"
        f"symbol: {args.name}\n"
        f"signature: {signature}\n"
        f"doc_chars: {len(doc)}\n"
        "source: inspect.signature + inspect.getdoc (no source read)\n"
        "\n"
    )
    body = doc if args.max_chars <= 0 else doc[:args.max_chars]
    text = header + body
    if args.out:
        path = pathlib.Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + ("\n" if not text.endswith("\n") else ""))
        print(f"api_doc: wrote {path} ({len(body)} doc chars)")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
