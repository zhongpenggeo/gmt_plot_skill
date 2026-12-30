#!/usr/bin/env python3
"""Search and verify the curated CPT catalog.

    python cpt_lookup.py --query 地形 --limit 3
    python cpt_lookup.py --category magnetotelluric --purpose phase
    python cpt_lookup.py --show terrain_global_geo --json
    python cpt_lookup.py --validate
    python cpt_lookup.py --self-test
    python cpt_lookup.py --verify

The catalog is a recommendation layer, not a replacement for data-driven range
selection.  Use the returned plan_spec as the starting point, then adjust range
to the actual data and keep layer cmap and colorbar cpt identical.
"""
import argparse
import json
import pathlib
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
CATALOG = HERE.parent / "references" / "cpt-catalog.json"

CPT_TYPES = {"sequential", "diverging", "cyclic", "categorical", "terrain"}
SOURCE_KINDS = {"gmt_builtin", "gmt_geological", "external"}


def load_catalog(path=CATALOG):
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise ValueError(f"{path}: entries must be a list")
    return data, entries


def _gmt_sharedir():
    try:
        result = subprocess.run(["gmt", "--show-sharedir"], capture_output=True,
                                check=False, text=True, timeout=10)
    except Exception:
        return None
    path = (result.stdout or "").strip()
    return pathlib.Path(path) if path else None


def resolve_source(entry):
    source = entry.get("source", {})
    kind = source.get("kind")
    if kind == "gmt_builtin":
        return {"kind": kind, "cmap": source.get("name"), "path": None, "copy_command": None}
    if kind == "gmt_geological":
        sharedir = _gmt_sharedir()
        path = sharedir / "cpt" / source["relative_path"] if sharedir else None
        copy_command = f"cp '{path}' data/{path.name}" if path else None
        return {"kind": kind, "cmap": str(path) if path else None, "path": str(path) if path else None,
                "copy_command": copy_command}
    if kind == "external":
        local = pathlib.Path("data") / source.get("local_name", "")
        return {"kind": kind, "cmap": str(local), "path": str(local) if local.is_file() else None,
                "copy_command": None, "url": source.get("url")}
    return {"kind": kind, "cmap": None, "path": None, "copy_command": None}


def validate(entries):
    errors = []
    seen = set()
    required = {"id", "label", "category", "cpt_type", "purpose", "source",
                "plan_spec", "recommended_for", "avoid_for", "notes", "verified"}
    for entry in entries:
        eid = entry.get("id", "<missing id>")
        if eid in seen:
            errors.append(f"{eid}: duplicate id")
        seen.add(eid)
        missing = required - set(entry)
        if missing:
            errors.append(f"{eid}: missing {sorted(missing)}")
        if entry.get("cpt_type") not in CPT_TYPES:
            errors.append(f"{eid}: invalid cpt_type {entry.get('cpt_type')!r}")
        source = entry.get("source", {})
        if source.get("kind") not in SOURCE_KINDS:
            errors.append(f"{eid}: invalid source.kind {source.get('kind')!r}")
        if source.get("kind") == "gmt_builtin" and not source.get("name"):
            errors.append(f"{eid}: gmt_builtin missing name")
        if source.get("kind") == "gmt_geological" and not source.get("relative_path"):
            errors.append(f"{eid}: gmt_geological missing relative_path")
        if source.get("kind") == "external" and not source.get("url"):
            errors.append(f"{eid}: external missing url")
        spec = entry.get("plan_spec", {})
        for key in ("cmap", "cpt", "label"):
            if key not in spec:
                errors.append(f"{eid}: plan_spec missing {key}")
        for key in ("cmap", "cpt"):
            item = spec.get(key, {})
            if not item.get("base"):
                errors.append(f"{eid}: {key}.base is empty")
            rng = item.get("range")
            if not (isinstance(rng, list) and len(rng) in {2, 3}
                    and all(isinstance(v, (int, float)) for v in rng)):
                errors.append(f"{eid}: {key}.range must be 2 or 3 numbers")
        if spec.get("cmap") != spec.get("cpt"):
            errors.append(f"{eid}: plan_spec.cmap and plan_spec.cpt must be identical")
    return errors


def _gmt_command(entry):
    source = entry.get("source", {})
    spec = entry.get("plan_spec", {}).get("cmap", {})
    rng = spec.get("range", [0, 1, 0.1])
    if len(rng) == 2:
        rng = [rng[0], rng[1], (rng[1] - rng[0]) / 10 or 0.1]
    if source.get("kind") == "gmt_builtin":
        cpt = source["name"]
    elif source.get("kind") == "gmt_geological":
        resolved = resolve_source(entry)["path"]
        if not resolved:
            return None, "GMT sharedir unavailable"
        cpt = resolved
    else:
        return None, "external CPT is not auto-verified"
    return ["gmt", "makecpt", f"-C{cpt}", f"-T{rng[0]}/{rng[1]}/{rng[2]}"], None


def verify(entries, verbose=False):
    errors = []
    verified = 0
    skipped = []
    if not shutil.which("gmt"):
        return ["gmt is not on PATH; run --verify inside the GMT environment"], verified, skipped
    for entry in entries:
        command, reason = _gmt_command(entry)
        if command is None:
            skipped.append((entry, reason))
            if verbose:
                print(f"SKIP {entry['id']}: {reason}")
            continue
        result = subprocess.run(command, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, text=True, check=False)
        if result.returncode != 0:
            errors.append(f"{entry['id']}: {' '.join(command)} -> {result.stderr.strip()[:240]}")
        else:
            verified += 1
            if verbose:
                print(f"PASS {entry['id']}: {' '.join(command)}")
    return errors, verified, skipped


def score(entry, args):
    if args.category and entry.get("category") != args.category:
        return None
    if args.type and entry.get("cpt_type") != args.type:
        return None
    if args.purpose and args.purpose not in entry.get("purpose", []):
        return None
    terms = [term.lower() for term in (args.query or "").split() if term.strip()]
    strong = " ".join([
        entry.get("id", ""), entry.get("label", ""), entry.get("category", ""),
        " ".join(entry.get("aliases", [])), " ".join(entry.get("purpose", [])),
    ]).lower()
    recommended = " ".join(entry.get("recommended_for", [])).lower()
    notes = entry.get("notes", "").lower()
    text_score = sum(
        5 * (term in strong) + 2 * (term in recommended) + (term in notes)
        for term in terms
    )
    if terms and text_score == 0:
        return None
    return text_score + (2 if entry.get("verified") else 0)


def search(entries, args):
    scored = []
    for index, entry in enumerate(entries):
        value = score(entry, args)
        if value is not None:
            scored.append((value, index, entry))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [entry for _, _, entry in scored[:max(1, args.limit)]]


def self_test(entries):
    errors = validate(entries)
    expected = {
        "地形": "terrain_global_geo",
        "波形": "waveform_signed_seis",
        "大地电磁": "mt_resistivity_turbo",
        "中立": "neutral_gray",
        "地质图": "geology_periods",
    }
    for query, expected_id in expected.items():
        args = argparse.Namespace(query=query, category=None, purpose=None,
                                  type=None, limit=3)
        ids = [entry["id"] for entry in search(entries, args)]
        if expected_id not in ids:
            errors.append(f"self-test query {query!r}: expected {expected_id}, got {ids}")

    args = argparse.Namespace(query=None, category="magnetotelluric",
                              purpose="phase", type=None, limit=3)
    ids = [entry["id"] for entry in search(entries, args)]
    if ids[:1] != ["mt_phase_cyclic_phase"]:
        errors.append(f"self-test MT phase: expected mt_phase_cyclic_phase, got {ids}")
    return errors


def compact(entry):
    resolved = resolve_source(entry)
    return {
        "id": entry["id"],
        "label": entry["label"],
        "category": entry["category"],
        "cpt_type": entry["cpt_type"],
        "purpose": entry["purpose"],
        "aliases": entry.get("aliases", []),
        "source": entry["source"],
        "resolved": resolved,
        "plan_spec": entry["plan_spec"],
        "recommended_for": entry.get("recommended_for", []),
        "avoid_for": entry.get("avoid_for", []),
        "notes": entry.get("notes", ""),
        "verified": entry.get("verified", False),
    }


def print_entry(item):
    print(f"{item['id']}: {item['label']}")
    print(f"  category: {item['category']}  type: {item['cpt_type']}  verified: {item['verified']}")
    print(f"  purpose: {', '.join(item['purpose'])}")
    print(f"  plan_spec: {json.dumps(item['plan_spec'], ensure_ascii=False)}")
    print(f"  recommended_for: {'; '.join(item['recommended_for'])}")
    print(f"  avoid_for: {'; '.join(item['avoid_for'])}")
    if item["resolved"].get("path"):
        print(f"  resolved_path: {item['resolved']['path']}")
    if item["resolved"].get("copy_command"):
        print(f"  copy: {item['resolved']['copy_command']}")
    if item["notes"]:
        print(f"  notes: {item['notes']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--query", help="free-text query, Chinese or English")
    ap.add_argument("--category", help="category id, e.g. terrain/seismology/magnetotelluric/geology")
    ap.add_argument("--purpose", help="purpose id, e.g. topography/waveform/phase")
    ap.add_argument("--type", dest="type", choices=sorted(CPT_TYPES), help="CPT type")
    ap.add_argument("--show", metavar="ID", help="show one catalog entry")
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--self-test", action="store_true",
                    help="validate catalog and assert representative query rankings")
    ap.add_argument("--verify", action="store_true", help="run gmt makecpt for built-in/geological entries")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    _, entries = load_catalog()
    errors = validate(entries)
    if errors:
        for error in errors:
            print(f"FAIL {error}", file=sys.stderr)
        return 1
    if args.validate:
        print(f"PASS CPT catalog: {len(entries)} entries")
        return 0
    if args.self_test:
        errors = self_test(entries)
        if errors:
            for error in errors:
                print(f"FAIL {error}", file=sys.stderr)
            return 1
        print(f"PASS CPT self-test: {len(entries)} entries, 6 representative queries")
        return 0
    if args.verify:
        errors, verified, skipped = verify(entries, verbose=args.verbose)
        if errors:
            for error in errors:
                print(f"FAIL {error}", file=sys.stderr)
            return 1
        skipped_external = sum(
            1 for entry, _ in skipped if entry.get("source", {}).get("kind") == "external"
        )
        skipped_other = len(skipped) - skipped_external
        print(f"PASS CPT verification: {verified} verified, "
              f"{skipped_external} skipped external")
        if skipped_other:
            print(f"INFO CPT verification: {skipped_other} skipped for other reasons")
        return 0
    if args.list:
        for entry in entries:
            print(f"{entry['id']:28s} {entry['category']:16s} {entry['cpt_type']:12s} {entry['label']}")
        return 0
    if args.show:
        for entry in entries:
            if entry["id"] == args.show:
                item = compact(entry)
                if args.json:
                    print(json.dumps(item, ensure_ascii=False, indent=2))
                else:
                    print_entry(item)
                return 0
        print(f"unknown CPT entry: {args.show}", file=sys.stderr)
        return 2

    results = [compact(entry) for entry in search(entries, args)]
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0
    if not results:
        print("no matching CPT; use --list or a broader query", file=sys.stderr)
        return 2
    for index, item in enumerate(results, 1):
        print(f"[{index}] {item['id']}: {item['label']}")
        print(f"    {item['plan_spec']}")
        print(f"    recommended: {'; '.join(item['recommended_for'])}")
        print(f"    avoid: {'; '.join(item['avoid_for'])}")
        if item["notes"]:
            print(f"    notes: {item['notes']}")
        if item["resolved"].get("path"):
            print(f"    resolved={item['resolved']['path']}")
        if item["resolved"].get("copy_command"):
            print(f"    copy={item['resolved']['copy_command']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
