#!/usr/bin/env python3
"""Read, audit and recolour OGR/GMT polygon files.

OGR/GMT stores attributes **after** the segment header, one ring per ``>``::

    >
    # @D31581396321.161|1523494.938||J|J
    # @P
    121.9 53.3
    ...
    >
    ...                       # next ring of the same feature (a hole)
    # @D...                    # first ring of the next feature

The ``# @N`` line names the columns (typically
``AREA|PERIMETER|TYPE|GLG|GEN_GLG``).  A parser that treats ``@D`` as belonging
to the *next* ``>`` shifts every feature by one - the bug that painted the
Sea of Japan with the previous feature's colour in case00.

This module is the single implementation used by the ``categorical`` layer and
by ``audit_ogr_gmt.py``.  It is deliberately dependency-free (no PyGMT).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from collections import Counter

NAMED = {
    "gray": (128, 128, 128), "grey": (128, 128, 128),
    "white": (255, 255, 255), "black": (0, 0, 0),
    "skyblue": (135, 206, 235),
}
RGB_RE = re.compile(r"^(\d{1,3})/(\d{1,3})/(\d{1,3})$")
DEFAULT_FIELD = "GEN_GLG"


def rgb(token):
    token = token.strip()
    if token.lower() in NAMED:
        return NAMED[token.lower()]
    m = RGB_RE.match(token)
    if not m:
        raise ValueError(f"unsupported CPT colour {token!r}")
    vals = tuple(int(v) for v in m.groups())
    if any(v > 255 for v in vals):
        raise ValueError(f"CPT colour out of range: {token!r}")
    return vals


def read_cpt(path):
    """Return ``{category: (r,g,b)}`` plus ordered ``[(key, rgb, label)]``."""
    table, entries = {}, []
    for raw in pathlib.Path(path).read_text(encoding="utf-8",
                                            errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ";" not in line:
            continue
        left, label = line.split(";", 1)
        bits = left.split()
        if len(bits) < 2:
            continue
        key, colour = bits[0], bits[1]
        # Only labelled entries are categories.  Bare B/F/N lines (no ";")
        # are GMT background/foreground/NaN and never reach this point.
        rgbv = rgb(colour)
        table[key] = rgbv
        entries.append((key, rgbv, label.strip()))
    return table, entries


def read_ogr_gmt(path):
    """Return ``(columns, rings)``.

    Each ring is ``{"attrs": list[str]|None, "explicit": bool,
    "coords": [(float, float)], "line": int}``.  ``explicit`` is True for the
    first ring of a feature (the one with ``@D``); following rings inherit the
    same attributes and are treated as holes/parts of that feature.
    """
    columns, rings = [], []
    cur = None
    inherited = None
    for lineno, raw in enumerate(pathlib.Path(path).open(encoding="utf-8",
                                                         errors="replace"), 1):
        line = raw.rstrip("\n")
        if line.startswith("# @N"):
            columns = [c.strip() for c in line[4:].strip().split("|")]
            continue
        if line.startswith("# @D"):
            inherited = [v.strip() for v in line[4:].strip().split("|")]
            if cur is not None:
                cur["attrs"] = inherited
                cur["explicit"] = True
            continue
        if line.startswith(">"):
            # A ring header may be bare ">" or carry OGR flags; either way a
            # new ring starts here and inherits the current feature attrs.
            cur = {"attrs": inherited, "explicit": False, "coords": [],
                   "line": lineno}
            rings.append(cur)
            continue
        if not line or line.startswith("#"):
            continue
        if cur is None:
            continue
        try:
            x, y = line.split()[:2]
            float(x), float(y)
        except ValueError:
            continue
        cur["coords"].append((float(x), float(y)))
    return columns, rings


def apply_aliases(table, aliases):
    """Map data categories to CPT keys, e.g. ``N`` -> ``\\N`` in geoage.cpt."""
    out = dict(table)
    for src, dst in (aliases or {}).items():
        if src not in out and dst in out:
            out[src] = out[dst]
    return out


def field_index(columns, field):
    if columns and field in columns:
        return columns.index(field)
    # OGR/GMT default column order for geo3al and similar files.
    return {"AREA": 0, "PERIMETER": 1, "TYPE": 2, "GLG": 3,
            "GEN_GLG": 4}.get(field, 4)


def audit(path, cpt_path, field=DEFAULT_FIELD, aliases=None):
    columns, rings = read_ogr_gmt(path)
    table, _ = read_cpt(cpt_path)
    table = apply_aliases(table, aliases)
    idx = field_index(columns, field)
    missing, short, categories, unresolved = [], [], Counter(), Counter()
    for ring in rings:
        attrs = ring["attrs"]
        if attrs is None:
            missing.append(ring["line"])
            continue
        if len(attrs) <= idx or not attrs[idx]:
            short.append(ring["line"])
            continue
        cat = attrs[idx]
        categories[cat] += 1
        if cat not in table:
            unresolved[cat] += 1
    features = sum(1 for r in rings if r["explicit"])
    out = {
        "data": str(path),
        "cpt": str(cpt_path),
        "field": field,
        "columns": columns,
        "rings": len(rings),
        "features": features,
        "rings_without_attrs": len(missing),
        "rings_with_empty_field": len(short),
        "categories": dict(categories.most_common()),
        "unresolved": dict(unresolved.most_common()),
        "first_missing_lines": missing[:10],
        "first_empty_lines": short[:10],
        "aliases": dict(aliases or {}),
    }
    return out


def write_category_gmt(path, cpt_path, out_path, field=DEFAULT_FIELD,
                       missing_colour=(200, 200, 200), aliases=None):
    """Write one ``> -G`` segment per ring, in the file's original order."""
    columns, rings = read_ogr_gmt(path)
    table, _ = read_cpt(cpt_path)
    table = apply_aliases(table, aliases)
    idx = field_index(columns, field)
    lines, used_missing = [], 0
    for ring in rings:
        if not ring["coords"]:
            continue
        attrs = ring["attrs"]
        cat = attrs[idx] if attrs and len(attrs) > idx else None
        colour = table.get(cat)
        if colour is None:
            colour = missing_colour
            used_missing += 1
        lines.append("> -G{}/{}/{}".format(*colour))
        lines.extend(f"{x:g} {y:g}" for x, y in ring["coords"])
    pathlib.Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(out_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"rings": sum(1 for r in rings if r["coords"]),
            "missing_colour": used_missing}


def main():
    ap = argparse.ArgumentParser(description="Audit an OGR/GMT polygon file")
    ap.add_argument("data")
    ap.add_argument("--cpt", required=True)
    ap.add_argument("--field", default=DEFAULT_FIELD,
                    help="category column name (default: GEN_GLG)")
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--alias", action="append", default=[],
                    metavar="DATA=CPT",
                    help="map a data category to a CPT key, e.g. N=\\\\N")
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 if any category is missing from the CPT")
    args = ap.parse_args()
    aliases = {}
    for item in args.alias:
        if "=" not in item:
            ap.error(f"--alias expects DATA=CPT, got {item!r}")
        k, v = item.split("=", 1)
        aliases[k] = v
    info = audit(args.data, args.cpt, args.field, aliases)
    if args.json_out:
        pathlib.Path(args.json_out).write_text(
            json.dumps(info, ensure_ascii=False, indent=2))
    print(f"{args.data}: {info['rings']} rings, {info['features']} features, "
          f"field={info['field']}")
    print(f"  columns: {info['columns']}")
    print(f"  rings without @D attrs: {info['rings_without_attrs']}")
    print(f"  rings with empty field: {info['rings_with_empty_field']}")
    print(f"  categories: {len(info['categories'])}; "
          f"unresolved in CPT: {len(info['unresolved'])}")
    if info["unresolved"]:
        print(f"  unresolved: {info['unresolved']}")
    if info["first_missing_lines"]:
        print(f"  first missing @D lines: {info['first_missing_lines']}")
    bad = info["rings_without_attrs"] or info["rings_with_empty_field"]
    if args.strict and info["unresolved"]:
        bad = True
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())