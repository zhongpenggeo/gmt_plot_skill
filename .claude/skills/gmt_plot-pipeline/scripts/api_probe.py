#!/usr/bin/env python3
"""Probe PyGMT signatures/docstrings and maintain versioned snapshots.

    python api_probe.py pygmt.Figure.legend --section Parameters
    python api_probe.py pygmt.Figure.grdimage --json
    python api_probe.py --write-snapshot
    python api_probe.py --write-snapshot --out build/api-snapshot.json
    python api_probe.py --list-snapshots
    python api_probe.py pygmt.Figure.legend --snapshot <path>

Live probing uses inspect.signature + inspect.getdoc only. It never reads
site-packages source. Snapshots are generated from the current environment and
are invalidated by a PyGMT/GMT version change.
"""
import argparse
import datetime as dt
import inspect
import json
import pathlib
import platform
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
SNAPSHOT_DIR = HERE.parent / "references" / "api-snapshots"

DEFAULT_SYMBOLS = [
    "pygmt.Figure.basemap",
    "pygmt.Figure.grdimage",
    "pygmt.Figure.grdcontour",
    "pygmt.Figure.grdview",
    "pygmt.Figure.colorbar",
    "pygmt.Figure.legend",
    "pygmt.Figure.coast",
    "pygmt.Figure.plot",
    "pygmt.Figure.meca",
    "pygmt.Figure.inset",
    "pygmt.Figure.subplot",
    "pygmt.Figure.histogram",
    "pygmt.Figure.text",
    "pygmt.Figure.plot3d",
    "pygmt.Figure.savefig",
    "pygmt.load_dataarray",
    "pygmt.grdinfo",
]


def _resolve(name):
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
    heading = re.compile(
        rf"(?ms)^{re.escape(name)}\s*\n[-=~]+\s*\n(.*?)(?=^[A-Z][^\n]*\n[-=~]+\s*$|\Z)"
    )
    match = heading.search(doc)
    return match.group(1).strip() if match else ""


def _doc_section_names(doc):
    return re.findall(r"(?m)^([A-Z][^\n]*)\n[-=~]+\s*$", doc)


def _gmt_version():
    try:
        result = subprocess.run(["gmt", "--version"], capture_output=True,
                                check=False, text=True, timeout=10)
    except Exception:
        return "unknown"
    text = (result.stdout or result.stderr).strip()
    return text.splitlines()[0] if text else "unknown"


def _safe_version(value):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("_") or "unknown"


def _snapshot_name(pygmt_version, gmt_version):
    return f"pygmt-{_safe_version(pygmt_version)}-gmt-{_safe_version(gmt_version)}.json"


def _latest_snapshot():
    snapshots = sorted(SNAPSHOT_DIR.glob("*.json"))
    return snapshots[-1] if snapshots else None


def _probe_one(name, max_chars=4000):
    pygmt, obj = _resolve(name)
    try:
        signature = str(inspect.signature(obj))
        parameters = [
            param.name for param in inspect.signature(obj).parameters.values()
            if param.name not in {"self", "cls"}
        ]
    except (TypeError, ValueError):
        signature = "(signature unavailable)"
        parameters = []
    doc = inspect.getdoc(obj) or ""
    sections = _doc_section_names(doc)
    parameter_doc = _section(doc, "Parameters")
    if max_chars > 0:
        parameter_doc = parameter_doc[:max_chars]
    return {
        "signature": signature,
        "parameters": parameters,
        "doc_sections": sections,
        "parameter_doc": parameter_doc,
        "doc_chars": len(doc),
        "pygmt_version": getattr(pygmt, "__version__", "unknown"),
    }


def build_snapshot(names, max_chars=4000):
    pygmt, _ = _resolve("pygmt")
    pygmt_version = getattr(pygmt, "__version__", "unknown")
    gmt_version = _gmt_version()
    symbols = {}
    for name in names:
        symbols[name] = _probe_one(name, max_chars=max_chars)
    return {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "pygmt_version": pygmt_version,
        "gmt_version": gmt_version,
        "python_version": platform.python_version(),
        "source": "inspect.signature + inspect.getdoc (no source read)",
        "symbols": symbols,
    }


def load_snapshot(path):
    data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(data.get("symbols"), dict):
        raise ValueError(f"{path}: missing symbols object")
    return data


def validate_snapshot(path):
    errors = []
    try:
        data = load_snapshot(path)
    except Exception as exc:  # noqa: BLE001 - report malformed snapshot
        return [f"{path}: {exc}"]
    for key in ("schema_version", "generated_at", "pygmt_version", "gmt_version"):
        if not data.get(key):
            errors.append(f"{path}: missing {key}")
    symbols = data.get("symbols", {})
    if not symbols:
        errors.append(f"{path}: no symbols")
    for name, item in symbols.items():
        if not item.get("signature"):
            errors.append(f"{path}: {name}: missing signature")
        if not isinstance(item.get("parameters"), list):
            errors.append(f"{path}: {name}: parameters must be a list")
    return errors


def snapshot_probe(snapshot, name, section="", max_chars=4000):
    symbols = snapshot["symbols"]
    if name not in symbols:
        raise KeyError(f"{name} not present in snapshot")
    item = dict(symbols[name])
    if section:
        if section != "Parameters":
            raise KeyError(f"snapshot only stores Parameters section, not {section}")
        item["doc"] = item.get("parameter_doc", "")
    else:
        item["doc"] = item.get("parameter_doc", "")
    if max_chars > 0:
        item["doc"] = item.get("doc", "")[:max_chars]
    item["probe_source"] = "snapshot"
    item["pygmt_version"] = snapshot.get("pygmt_version", "unknown")
    item["gmt_version"] = snapshot.get("gmt_version", "unknown")
    return item


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("name", nargs="?", help="PyGMT object, e.g. pygmt.Figure.legend")
    ap.add_argument("--section", help="print only a docstring section, e.g. Parameters")
    ap.add_argument("--max-chars", type=int, default=4000,
                    help="truncate printed doc/parameter text; 0 means no limit")
    ap.add_argument("--json", action="store_true", help="emit JSON")
    ap.add_argument("--snapshot", help="snapshot file to read when live PyGMT is unavailable")
    ap.add_argument("--write-snapshot", action="store_true", help="write a versioned snapshot")
    ap.add_argument("--out", help="snapshot output path (default: references/api-snapshots/<version>.json)")
    ap.add_argument("--list-snapshots", action="store_true", help="list generated snapshots")
    ap.add_argument("--validate-snapshots", action="store_true", help="validate snapshot JSON files")
    args = ap.parse_args()

    if args.list_snapshots:
        for path in sorted(SNAPSHOT_DIR.glob("*.json")):
            data = load_snapshot(path)
            print(f"{path.name}\tpygmt {data.get('pygmt_version')}\tgmt {data.get('gmt_version')}")
        return 0

    if args.validate_snapshots:
        paths = sorted(SNAPSHOT_DIR.glob("*.json"))
        if not paths:
            print(f"api_probe: no snapshots under {SNAPSHOT_DIR}", file=sys.stderr)
            return 2
        errors = []
        for path in paths:
            errors.extend(validate_snapshot(path))
        if errors:
            for error in errors:
                print(f"FAIL {error}", file=sys.stderr)
            return 1
        print(f"PASS api snapshots: {len(paths)} file(s)")
        return 0

    if args.write_snapshot:
        names = [args.name] if args.name else DEFAULT_SYMBOLS
        try:
            snapshot = build_snapshot(names, max_chars=args.max_chars if args.max_chars > 0 else 0)
        except Exception as exc:  # noqa: BLE001 - exact import/signature error
            print(f"api_probe: cannot build snapshot: {exc}", file=sys.stderr)
            return 2
        out = pathlib.Path(args.out) if args.out else SNAPSHOT_DIR / _snapshot_name(
            snapshot["pygmt_version"], snapshot["gmt_version"]
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"api_probe: wrote {out} ({len(snapshot['symbols'])} symbols)")
        return 0

    if not args.name:
        ap.error("name is required unless --write-snapshot/--list-snapshots is used")

    try:
        live = _probe_one(args.name, max_chars=args.max_chars if args.max_chars > 0 else 0)
        doc = inspect.getdoc(_resolve(args.name)[1]) or ""
        if args.section:
            doc = _section(doc, args.section)
            if not doc:
                print(f"api_probe: section {args.section!r} not found in {args.name}", file=sys.stderr)
                return 2
        if args.max_chars > 0:
            doc = doc[:args.max_chars]
        result = {**live, "doc": doc, "probe_source": "live", "gmt_version": _gmt_version()}
    except Exception as exc:  # noqa: BLE001 - fall back to a snapshot if available
        snapshot_path = pathlib.Path(args.snapshot) if args.snapshot else _latest_snapshot()
        if not snapshot_path or not snapshot_path.is_file():
            print(f"api_probe: live probe failed: {exc}", file=sys.stderr)
            return 2
        try:
            result = snapshot_probe(load_snapshot(snapshot_path), args.name, args.section,
                                    args.max_chars)
        except Exception as snapshot_exc:  # noqa: BLE001
            print(f"api_probe: live probe failed ({exc}); snapshot failed ({snapshot_exc})",
                  file=sys.stderr)
            return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    print(f"pygmt: {result.get('pygmt_version', 'unknown')}")
    print(f"gmt: {result.get('gmt_version', 'unknown')}")
    print(f"symbol: {args.name}")
    print(f"probe_source: {result.get('probe_source', 'unknown')}")
    print(f"signature: {result.get('signature', '(unavailable)')}")
    print(f"parameters: {', '.join(result.get('parameters', []))}")
    if args.section:
        print(f"section: {args.section}")
    print()
    print(result.get("doc", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
