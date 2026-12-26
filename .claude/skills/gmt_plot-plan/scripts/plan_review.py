#!/usr/bin/env python3
"""Show, record, and check the human review of a GMT plan.

The confirmation interface is the complete ``plan.md`` -- never a JSON dump.
The machine-readable source remains ``plan.json``; this script only keeps the
small audit record ``plan_review.json`` and decides whether the current plan
still has the risk class the user approved.

    python plan_review.py show plan.json [--plan-md PATH] [--review PATH]
    python plan_review.py record plan.json --decision confirmed --note "..."
    python plan_review.py check plan.json [--require]

Risk changes are deliberately narrow: render mode, fallback identity, and the
presence of top-level raw layers.  Ordinary numeric edits do not require a new
confirmation, even though they change ``plan_sha256``.
"""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def _default_review_path(plan_path):
    return Path(plan_path).with_name("plan_review.json")


def _load_plan(plan_path):
    plan = json.loads(Path(plan_path).read_text())
    if not isinstance(plan, dict):
        raise ValueError("plan.json 顶层必须是 JSON 对象")
    return plan


def _load_review(review_path):
    path = Path(review_path)
    if not path.exists():
        return None
    return json.loads(path.read_text())


def plan_sha256(plan_path):
    return hashlib.sha256(Path(plan_path).read_bytes()).hexdigest()


def risk_signature(plan):
    """The small set of route changes that require a fresh user decision."""
    route = plan.get("route") if isinstance(plan.get("route"), dict) else {}
    fallbacks = []
    for fallback in route.get("fallbacks") or []:
        if not isinstance(fallback, dict):
            continue
        fallbacks.append({
            "kind": str(fallback.get("kind") or ""),
            "target": str(fallback.get("target") or ""),
            "reference": str(fallback.get("reference") or ""),
        })
    fallbacks.sort(key=lambda item: (item["kind"], item["target"], item["reference"]))

    raw_layers = []
    for index, layer in enumerate(plan.get("layers") or []):
        if isinstance(layer, dict) and layer.get("type") == "raw":
            raw_layers.append(str(layer.get("id") or f"#{index}"))
    raw_layers.sort()

    return {
        "render_mode": str(plan.get("render_mode") or "structured"),
        "fallbacks": fallbacks,
        "raw_layers": raw_layers,
    }


def evaluate(plan, review):
    """Return a deterministic review state and the current risk signature."""
    current_risk = risk_signature(plan)
    if review is None:
        return {"state": "missing", "risk": current_risk}
    if not isinstance(review, dict):
        return {"state": "invalid", "risk": current_risk}
    if review.get("status") != "confirmed":
        state = "rejected" if review.get("status") == "rejected" else "invalid"
        return {"state": state, "risk": current_risk}
    if not isinstance(review.get("risk_signature"), dict):
        return {"state": "invalid", "risk": current_risk}
    if not isinstance(review.get("plan_sha256"), str):
        return {"state": "invalid", "risk": current_risk}
    if review.get("risk_signature") != current_risk:
        return {"state": "risk_changed", "risk": current_risk}
    return {"state": "confirmed", "risk": current_risk}


def _state_text(state):
    return {
        "missing": "未确认",
        "invalid": "确认记录无效",
        "rejected": "已拒绝",
        "risk_changed": "需要重新确认（渲染路线或 fallback 已变化）",
        "content_changed": "已确认（计划内容已更新，风险级别未变）",
        "confirmed": "已确认",
    }.get(state, state)


def _print_review(plan_path, review_path, require=False):
    try:
        plan = _load_plan(plan_path)
    except (OSError, ValueError) as exc:
        print(f"review: 无法读取计划：{exc}")
        return 1
    try:
        review = _load_review(review_path)
    except (OSError, ValueError) as exc:
        print(f"review: 无法读取确认记录：{exc}")
        return 1

    result = evaluate(plan, review)
    state = result["state"]
    if state == "confirmed":
        current_sha = plan_sha256(plan_path)
        if review.get("plan_sha256") != current_sha:
            state = "content_changed"

    if state in {"confirmed", "content_changed"}:
        print(f"review: {_state_text(state)}")
        return 0
    print(f"review: {_state_text(state)}")
    return 1 if require else 0


def cmd_show(args):
    plan_path = Path(args.plan)
    try:
        plan = _load_plan(plan_path)
    except (OSError, ValueError) as exc:
        print(f"review: 无法读取计划：{exc}", file=sys.stderr)
        return 1

    plan_md = Path(args.plan_md) if args.plan_md else plan_path.with_name("plan.md")
    if not plan_md.exists():
        print(f"review: {plan_md} 不存在；先运行 render_plan.py 生成完整计划",
              file=sys.stderr)
        return 1
    if plan_md.stat().st_mtime + 1 < plan_path.stat().st_mtime:
        print(f"review: {plan_md} 早于 plan.json；先重新运行 render_plan.py",
              file=sys.stderr)
        return 1

    review_path = Path(args.review) if args.review else _default_review_path(plan_path)
    try:
        review = _load_review(review_path)
    except (OSError, ValueError):
        review = None
    result = evaluate(plan, review)
    state = result["state"]
    if state == "confirmed":
        try:
            if review.get("plan_sha256") != plan_sha256(plan_path):
                state = "content_changed"
        except OSError:
            state = "invalid"

    text = plan_md.read_text()
    sys.stdout.write(text)
    if not text.endswith("\n"):
        sys.stdout.write("\n")
    print("\n---")
    print(f"确认状态：{_state_text(state)}。")
    if state in {"confirmed", "content_changed"}:
        print("如需修改，请直接说明；Agent 会更新计划并重新展示完整 plan.md。")
    else:
        print("请完整阅读以上计划后选择“同意/确认”，或直接说明要修改的项目。")
    return 0


def _review_reasons(plan, previous, current_risk):
    reasons = []
    if previous is None:
        reasons.append("first_plan")
    elif previous.get("risk_signature") != current_risk:
        reasons.append("risk_change")
    else:
        reasons.append("manual_recheck")
    mode = current_risk.get("render_mode", "structured")
    if mode != "structured":
        reasons.append(f"render_mode:{mode}")
    kinds = sorted({item["kind"] for item in current_risk.get("fallbacks", [])
                    if item.get("kind")})
    reasons.extend(f"fallback:{kind}" for kind in kinds)
    if current_risk.get("raw_layers"):
        reasons.append("raw_layer")
    return reasons


def cmd_record(args):
    plan_path = Path(args.plan)
    try:
        plan = _load_plan(plan_path)
    except (OSError, ValueError) as exc:
        print(f"review: 无法读取计划：{exc}", file=sys.stderr)
        return 1

    review_path = Path(args.review) if args.review else _default_review_path(plan_path)
    previous = None
    if review_path.exists():
        try:
            previous = _load_review(review_path)
        except (OSError, ValueError):
            previous = None

    current_risk = risk_signature(plan)
    payload = {
        "version": 1,
        "plan_sha256": plan_sha256(plan_path),
        "risk_signature": current_risk,
        "status": args.decision,
        "reviewed_by": args.reviewer,
        "reviewed_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "required_because": _review_reasons(plan, previous, current_risk),
        "note": args.note or "",
    }
    review_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = review_path.with_name(review_path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(review_path)
    print(f"review: wrote {review_path} ({args.decision})")
    return 0


def cmd_check(args):
    review_path = Path(args.review) if args.review else _default_review_path(args.plan)
    return _print_review(args.plan, review_path, require=args.require)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)

    show = sub.add_parser("show", help="print the complete plan.md")
    show.add_argument("plan")
    show.add_argument("--plan-md", default=None,
                      help="default: <plan-dir>/plan.md")
    show.add_argument("--review", default=None,
                      help="default: <plan-dir>/plan_review.json")

    record = sub.add_parser("record", help="record a user decision")
    record.add_argument("plan")
    record.add_argument("--decision", choices=("confirmed", "rejected"), required=True)
    record.add_argument("--note", default="")
    record.add_argument("--reviewer", default="user")
    record.add_argument("--review", default=None,
                        help="default: <plan-dir>/plan_review.json")

    check = sub.add_parser("check", help="check whether confirmation is current")
    check.add_argument("plan")
    check.add_argument("--require", action="store_true",
                       help="exit 1 unless a confirmed record with the current risk exists")
    check.add_argument("--review", default=None,
                       help="default: <plan-dir>/plan_review.json")

    args = ap.parse_args()
    if args.command == "show":
        return cmd_show(args)
    if args.command == "record":
        return cmd_record(args)
    return cmd_check(args)


if __name__ == "__main__":
    sys.exit(main())
