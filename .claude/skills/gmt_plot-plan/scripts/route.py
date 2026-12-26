#!/usr/bin/env python3
"""Query the canonical GMT figure-pattern registry.

    python route.py --list
    python route.py --list --json
    python route.py --show single_map

The registry is the machine-readable companion of
``references/pattern-catalog.md``.  It maps common figure families to a
default render route and to published plan examples, templates, and guides.
"""
import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
REGISTRY = HERE.parent / "references" / "pattern-catalog.json"
SKILLS_ROOT = HERE.parents[1]

SKELETON_KEYS = ("route", "render_mode", "figure", "map", "layout", "layers",
                 "elements", "relations", "acceptance")

GENERIC_PITFALLS = [
    "anchor/offset_cm 以元素同名角为基准；往框内放用负偏移，框外色标用正偏移。",
    "cpt 写在图层与 colorbar 上时要一致；dict 里给 range，色标 label/frame 不要漏。",
    "acceptance 每项必须有 check.type（relation/containment/visual）；"
    "结构不对时先跑 preflight.py --fix，不要反复手改。",
    "acceptance 的 visual 项不会自动通过；渲染后看 build/inspect/summary.md 再填证据。",
]


def load_registry():
    data = json.loads(REGISTRY.read_text())
    patterns = data.get("patterns")
    if not isinstance(patterns, list):
        raise SystemExit(f"{REGISTRY}: patterns must be a list")
    return data


def find_pattern(patterns, name):
    wanted = str(name).strip().lower()
    for pattern in patterns:
        ids = [pattern.get("id")] + list(pattern.get("aliases") or [])
        if wanted in {str(value).lower() for value in ids if value}:
            return pattern
    return None


def ordered_references(pattern):
    """Return references in the order the selected route should read them."""
    examples = list(pattern.get("examples") or [])
    templates = list(pattern.get("templates") or [])
    references = list(pattern.get("references") or [])
    if pattern.get("default_mode") == "template":
        return templates + examples + references
    return examples + templates + references


def route_skeleton(pattern):
    refs = ordered_references(pattern)
    reference = refs[0] if refs else ""
    mode = pattern.get("default_mode", "structured")
    fallbacks = []
    if mode in ("template", "handwritten"):
        # R27 requires an explicit fallback matching render_mode; without it
        # every template/handwritten v0 fails preflight.  The registry already
        # knows why this pattern cannot use the structured renderer.
        templates = list(pattern.get("templates") or [])
        target = (templates or refs or [""])[0]
        fallbacks.append({
            "kind": mode,
            "reason": f"{pattern['id']} 在结构化渲染器中无法完整表达，改用 {mode} 路线",
            "missing_capability": pattern.get("label") or pattern["id"],
            "reference": target,
            "requires_visual": [],
        })
    return {
        "route": {
            "pattern": pattern["id"],
            "reference": reference,
            "fallbacks": fallbacks
        }
    }


def _strip_private(value):
    if isinstance(value, dict):
        return {str(k): _strip_private(v) for k, v in value.items()
                if not str(k).startswith("_")
                and k not in {"case", "note", "description", "meta"}}
    if isinstance(value, list):
        return [_strip_private(v) for v in value]
    return value


def plan_skeleton(pattern):
    """A compact, copyable plan v0 based on the pattern's first example."""
    examples = list(pattern.get("examples") or [])
    if examples:
        path = SKILLS_ROOT / str(examples[0])
        try:
            raw = json.loads(path.read_text())
        except Exception:  # noqa: BLE001 - route must still work with a bad example
            raw = {}
        skeleton = {key: raw[key] for key in SKELETON_KEYS if key in raw}
    else:
        skeleton = {}
    skeleton = _strip_private(skeleton)
    skeleton["route"] = route_skeleton(pattern)["route"]
    skeleton.setdefault("render_mode", pattern.get("default_mode", "structured"))
    skeleton.setdefault("figure", {
        "width_cm": 17.5, "media": "auto", "dpi": 300, "base_font_pt": 8,
    })
    skeleton.setdefault("map", {
        "region": [0, 10, 0, 10], "projection": "M10c",
        "frame_cm": [10.0, 8.0], "color_layers": 0,
    })
    skeleton.setdefault("layers", [])
    skeleton.setdefault("elements", [])
    if pattern.get("default_mode") != "structured":
        skeleton.setdefault("layout", {
            "panels": {"rows": 1, "cols": 1, "gap_cm": 0},
        })
    skeleton.setdefault("acceptance", [])
    if not skeleton["acceptance"]:
        # The v0 must clear preflight R19, so every item carries a check.type.
        # One visual item is the cheapest valid contract; it is closed out in
        # build/visual_check.json after the render.
        skeleton["acceptance"] = [{
            "id": "A1",
            "check": {"type": "visual"},
            "text": "图面完整：区域、要素与标注均可见，文字不压框、不重叠",
        }]
    return skeleton


def commands(pattern):
    mode = pattern.get("default_mode", "structured")
    out = []
    if mode == "structured":
        out.extend([
            "python3 .claude/skills/gmt_plot-plan/scripts/preflight.py plan.json",
            "python3 .claude/skills/gmt_plot-pipeline/scripts/closeout.py "
            "--workdir . --render-plan plan.json",
        ])
    else:
        out.extend([
            "python3 .claude/skills/gmt_plot-plan/scripts/preflight.py plan.json",
            "# first materialise the runnable script from the referenced template",
            "python3 .claude/skills/gmt_plot-pipeline/scripts/closeout.py "
            "--workdir . --run-script build/plot.py",
        ])
    out.append("open build/inspect/summary.md, then fill "
               "build/visual_check.pending.json")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--list", action="store_true", help="list registered patterns")
    ap.add_argument("--json", action="store_true", help="emit JSON")
    ap.add_argument("--show", metavar="PATTERN", help="show one pattern and route skeleton")
    args = ap.parse_args()

    data = load_registry()
    patterns = data["patterns"]
    if args.show:
        pattern = find_pattern(patterns, args.show)
        if pattern is None:
            print(f"unknown pattern: {args.show}", file=sys.stderr)
            return 2
        payload = {
            "pattern": pattern,
            "route": route_skeleton(pattern)["route"],
            "read": ordered_references(pattern),
            "read_contract": (
                "Read route.reference before editing plan.json; for a fallback, "
                "also Read the first matching fallback.reference."
            ),
            "required_fields": [
                "route.pattern", "route.reference", "route.fallbacks",
                "render_mode", "figure.width_cm", "figure.base_font_pt",
                "map.region", "map.projection", "map.frame_cm",
                "layers or elements",
            ],
            "plan_skeleton": plan_skeleton(pattern),
            "commands": commands(pattern),
            "pitfalls": (list(pattern.get("pitfalls") or [])
                         + GENERIC_PITFALLS),
            "case_note": (
                "plan_skeleton is a working v0 from the first example; replace "
                "region/layers/elements for this request, then preflight."
                if pattern.get("examples") else
                "No example is registered for this pattern: the skeleton only "
                "fixes route/figure/map defaults and the render-mode fallback. "
                "Add layers/elements for your data, then preflight."
            ),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    for pattern in patterns:
        refs = ordered_references(pattern)
        first = refs[0] if refs else "-"
        aliases = ", ".join(pattern.get("aliases") or []) or "-"
        print(f"{pattern['id']:20s} {pattern.get('default_mode', 'structured'):10s} "
              f"{pattern.get('label', ''):52s} {first}")
        print(f"{'':20s} aliases: {aliases}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
