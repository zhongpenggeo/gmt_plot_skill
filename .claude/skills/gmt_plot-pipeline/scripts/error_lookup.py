#!/usr/bin/env python3
"""Look up verified error families in the GMT/PyGMT error playbook."""
import argparse
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
PLAYBOOK = HERE.parent / "references" / "error-playbook.json"


def load_playbook():
    data = json.loads(PLAYBOOK.read_text(encoding="utf-8"))
    rules = data.get("rules")
    if not isinstance(rules, list):
        raise ValueError(f"{PLAYBOOK}: rules must be a list")
    return data, rules


def validate(rules):
    errors = []
    required = {"id", "category", "diagnosis", "repair", "verification",
                "observed_in", "regression_risk"}
    seen = set()
    for rule in rules:
        rid = rule.get("id", "<missing id>")
        if rid in seen:
            errors.append(f"duplicate rule id: {rid}")
        seen.add(rid)
        missing = required - set(rule)
        if missing:
            errors.append(f"{rid}: missing {sorted(missing)}")
        if not rule.get("message_regex") and not rule.get("message_any"):
            errors.append(f"{rid}: no message matcher")
        for pattern in rule.get("message_regex", []):
            try:
                re.compile(pattern, re.IGNORECASE)
            except re.error as exc:
                errors.append(f"{rid}: bad regex {pattern!r}: {exc}")
        repair = rule.get("repair", {})
        if not repair.get("instruction"):
            errors.append(f"{rid}: missing repair.instruction")
    return errors


def matches(rule, message, module):
    module_any = rule.get("module_any", [])
    if module and module_any:
        wanted = module.lower()
        if not any(value.lower() in wanted or wanted in value.lower() for value in module_any):
            return False
    for pattern in rule.get("message_regex", []):
        if re.search(pattern, message, re.IGNORECASE):
            return True
    return any(value.lower() in message.lower() for value in rule.get("message_any", []))


def lookup(rules, message, module=""):
    hits = [rule for rule in rules if matches(rule, message, module)]
    return sorted(hits, key=lambda rule: (rule.get("category", ""), rule["id"]))


def format_rule(rule):
    repair = rule.get("repair", {})
    return {
        "id": rule["id"],
        "category": rule["category"],
        "diagnosis": rule["diagnosis"],
        "repair_kind": repair.get("kind", ""),
        "instruction": repair.get("instruction", ""),
        "safe_example": repair.get("safe_example", ""),
        "verification": rule.get("verification", {}),
        "regression_risk": rule.get("regression_risk", ""),
    }


SELF_TESTS = [
    ("GMTInvalidInput Unrecognized parameter 'no_clip'.", "pygmt.Figure.legend", "legend_no_clip_unsupported"),
    ("GMTInvalidInput Unrecognized parameter 'zscale'.", "pygmt.Figure.grdcontour", "grdcontour_zscale_unsupported"),
    ("ValueError: could not convert string to float: 'BJFS'", "np.loadtxt", "loadtxt_station_column"),
    ("ValueError: did not find a match in any of xarray's currently installed IO backends", "xarray.open_dataset", "xarray_netcdf_backend_missing"),
    ("TypeError: grdimage() expected a DataArray, got numpy.ndarray", "pygmt.Figure.grdimage", "grdimage_bare_ndarray"),
    ("FileNotFoundError: meca spec file not found", "pygmt.Figure.meca", "meca_plain_string_as_file"),
    ("GMTInvalidInput Unrecognized parameter 'map_frame'.", "pygmt.Figure.coast", "coast_map_frame_kwarg"),
    ("GMTInvalidInput Unrecognized parameter 'margin'.", "pygmt.Figure.inset", "inset_margin_offset_unsupported"),
    ("GMTInvalidInput Unrecognized parameter 'fill'.", "pygmt.Figure.basemap", "basemap_fill_unsupported"),
    ("GMTInvalidInput Unrecognized parameter 'xlabel'.", "pygmt.Figure.histogram", "histogram_xlabel_ylabel_unsupported"),
    ("ERROR: South outside -90..90", "psbasemap", "gmt_oblique_region_outside_latitude"),
]


def self_test(rules):
    errors = []
    for message, module, expected in SELF_TESTS:
        ids = [rule["id"] for rule in lookup(rules, message, module)]
        if expected not in ids:
            errors.append(f"{expected}: not matched by {message!r} ({ids})")
    return errors


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--message", help="traceback or error message")
    ap.add_argument("--module", default="", help="module/function name, e.g. pygmt.Figure.legend")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    _, rules = load_playbook()
    errors = validate(rules)
    if args.validate or args.self_test:
        if args.self_test:
            errors.extend(self_test(rules))
        if errors:
            for error in errors:
                print(f"FAIL {error}", file=sys.stderr)
            return 1
        print(f"PASS error playbook: {len(rules)} rules")
        return 0
    if args.list:
        for rule in rules:
            print(f"{rule['id']:42s} {rule['category']:10s} {rule['diagnosis']}")
        return 0
    if not args.message:
        ap.error("--message is required unless --list/--validate/--self-test is used")

    hits = lookup(rules, args.message, args.module)
    payload = [format_rule(rule) for rule in hits]
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif payload:
        for item in payload:
            print(f"{item['id']} [{item['category']}]")
            print(f"  {item['diagnosis']}")
            print(f"  repair: {item['instruction']}")
            print(f"  example: {item['safe_example']}")
            print(f"  risk: {item['regression_risk']}")
    else:
        print("no matching rule; query api_doc.py or gmt <module> -? next", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
