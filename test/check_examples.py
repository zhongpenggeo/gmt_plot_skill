#!/usr/bin/env python3
"""Keep gmt_plot-plan/references/plan-examples/ in sync with the test plans.

The examples are read-only copies shown to the plan skill; test/ owns the
truth.  Each example carries ``_source`` (repo-relative path); this script
diffs the two after dropping keys that are allowed to differ:

    _demo, _source   example-only annotations
    case, note       prose, rewritten for the example
    grid, data       data paths (the SCS example uses @earth_relief_05m)

    python test/check_examples.py [--verbose]

Exit code 1 on any drift, so run_all.py can call it after the cases.
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / ".claude" / "skills" / "gmt_plot-plan" / "references" / "plan-examples"
IGNORE = {"_demo", "_source", "case", "note", "grid", "data"}


def strip(obj):
    if isinstance(obj, dict):
        return {k: strip(v) for k, v in obj.items() if k not in IGNORE}
    if isinstance(obj, list):
        return [strip(v) for v in obj]
    return obj


def diff(a, b, path=""):
    """Yield human-readable paths where a and b differ."""
    if type(a) is not type(b):
        yield f"{path}: type {type(a).__name__} != {type(b).__name__}"
    elif isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                yield f"{path}.{k}: missing on one side"
            else:
                yield from diff(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list):
        if len(a) != len(b):
            yield f"{path}: length {len(a)} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            yield from diff(x, y, f"{path}[{i}]")
    elif a != b:
        yield f"{path}: {a!r} != {b!r}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--write", action="store_true",
                    help="regenerate examples from their _source (test/ stays the truth)")
    args = ap.parse_args()

    files = sorted(EXAMPLES.glob("*.json"))
    if not files:
        print(f"no examples under {EXAMPLES}")
        return 1

    bad = 0
    for ex in files:
        data = json.loads(ex.read_text())
        src = data.get("_source")
        if not src:
            print(f"FAIL {ex.name}: missing _source")
            bad += 1
            continue
        src_path = ROOT / src
        if not src_path.exists():
            print(f"FAIL {ex.name}: source {src} not found")
            bad += 1
            continue
        if args.write:
            plan = json.loads(src_path.read_text())
            plan.pop("case", None)
            plan.pop("note", None)
            if ex.name == "scs_relief.json":
                for layer in plan.get("layers", []):
                    if layer.get("grid"):
                        layer["grid"] = "@earth_relief_05m"
            plan["_demo"] = data.get("_demo", "")
            plan["_source"] = src
            ex.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
            print(f"wrote {ex.name} <- {src}")
            continue
        want = strip(json.loads(src_path.read_text()))
        got = strip(data)
        problems = list(diff(got, want))
        if problems:
            bad += 1
            print(f"FAIL {ex.name} vs {src}")
            for p in problems[:8]:
                print(f"     {p}")
            if len(problems) > 8:
                print(f"     ... {len(problems) - 8} more")
        elif args.verbose:
            print(f"ok   {ex.name} == {src}")

    print(f"{len(files) - bad}/{len(files)} examples in sync")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())