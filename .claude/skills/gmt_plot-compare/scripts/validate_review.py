#!/usr/bin/env python3
"""Validate the optional final-review JSON and normalise it for polish.

The reviewer (agent or API model) writes ``review_model.json``.  This script
checks the structure, clamps severities/dimensions to a known vocabulary,
recomputes the verdict from the findings (a model must not say "pass" while
listing a fail), and writes ``review_findings.json``.

The review is advisory: a fail finding does not fail the figure by itself.
Pass ``--strict`` when a project wants the model's fail findings to return a
non-zero exit code (2) in automation.

Usage:
    python validate_review.py build/review/review_model.json \
        [--out build/review/review_findings.json] [--strict]

Exit code: 0 valid, 1 invalid JSON/schema, 2 valid but --strict and any fail.
"""
import argparse
import json
import pathlib
import sys

SEVERITIES = {"fail", "warn", "info"}
DIMENSIONS = {"content", "data", "annotation", "layout", "requirement", "technical"}
SCORE_KEYS = ["geographic_accuracy", "data_presentation", "annotation_completeness",
              "layout_aesthetics", "requirement_consistency", "technical_quality"]

SEV_ALIASES = {
    "critical": "fail", "error": "fail", "must-fix": "fail", "must_fix": "fail",
    "warning": "warn", "minor": "warn", "suggestion": "info", "note": "info",
}
DIM_ALIASES = {
    "visual": "layout", "aesthetics": "layout", "layout_aesthetics": "layout",
    "geographic": "content", "geography": "content", "data_presentation": "data",
    "annotation_completeness": "annotation", "requirement_consistency": "requirement",
    "technical_quality": "technical",
}


def norm_sev(value):
    text = str(value or "").strip().lower()
    text = SEV_ALIASES.get(text, text)
    return text if text in SEVERITIES else None


def norm_dim(value):
    text = str(value or "").strip().lower()
    text = DIM_ALIASES.get(text, text)
    return text if text in DIMENSIONS else None


def norm_scores(raw, notes):
    scores = {}
    if not isinstance(raw, dict):
        return scores
    for key in SCORE_KEYS:
        if key not in raw:
            continue
        try:
            value = float(raw[key])
        except (TypeError, ValueError):
            notes.append(f"score {key!r} is not a number: {raw[key]!r}")
            continue
        if not 1 <= value <= 5:
            notes.append(f"score {key!r}={value:g} outside 1-5; clamped")
        scores[key] = max(1, min(5, int(round(value))))
    return scores


def validate(payload):
    """Return (normalised, errors, notes)."""
    errors, notes = [], []
    if not isinstance(payload, dict):
        return None, ["top level must be a JSON object"], notes
    if "verdict" not in payload:
        errors.append("missing 'verdict'")
    declared = str(payload.get("verdict", "")).strip().lower()
    if declared and declared not in {"pass", "warn", "fail"}:
        errors.append(f"verdict must be pass/warn/fail, got {declared!r}")

    findings_in = payload.get("findings")
    if findings_in is None:
        errors.append("missing 'findings'")
        findings_in = []
    elif not isinstance(findings_in, list):
        errors.append("'findings' must be a list")
        findings_in = []

    findings, seen = [], set()
    for i, item in enumerate(findings_in):
        if not isinstance(item, dict):
            errors.append(f"findings[{i}] must be an object")
            continue
        severity = norm_sev(item.get("severity"))
        dimension = norm_dim(item.get("dimension"))
        message = str(item.get("message") or "").strip()
        if not severity:
            errors.append(f"findings[{i}].severity must be fail/warn/info")
        if not dimension:
            errors.append(f"findings[{i}].dimension must be one of "
                          f"{sorted(DIMENSIONS)}")
        if not message:
            errors.append(f"findings[{i}].message must be non-empty")
        fid = str(item.get("id") or f"R{i + 1}").strip()
        if fid in seen:
            errors.append(f"duplicate finding id {fid!r}")
        seen.add(fid)
        confidence = item.get("confidence")
        if confidence is not None:
            try:
                confidence = max(0.0, min(1.0, float(confidence)))
            except (TypeError, ValueError):
                notes.append(f"findings[{i}].confidence is not a number; dropped")
                confidence = None
        findings.append({
            "id": fid,
            "severity": severity,
            "dimension": dimension,
            "message": message,
            "evidence": str(item.get("evidence") or "").strip(),
            "suggestion": str(item.get("suggestion") or "").strip(),
            "plan_path": str(item.get("plan_path") or "").strip(),
            "confidence": confidence,
        })

    if errors:
        return None, errors, notes

    counts = {s: sum(1 for x in findings if x["severity"] == s)
              for s in ("fail", "warn", "info")}
    recomputed = "fail" if counts["fail"] else ("warn" if counts["warn"] else "pass")
    if declared != recomputed:
        notes.append(f"declared verdict {declared!r} != findings ({recomputed}); "
                     f"using {recomputed!r}")
    scores = norm_scores(payload.get("scores"), notes)
    normalised = {
        "verdict": recomputed,
        "declared_verdict": declared,
        "summary": str(payload.get("summary") or "").strip(),
        "scores": scores,
        "counts": counts,
        "findings": findings,
        "notes": notes,
    }
    return normalised, [], notes


def main():
    ap = argparse.ArgumentParser(description="Validate optional final-review JSON")
    ap.add_argument("review", help="review_model.json written by the reviewer")
    ap.add_argument("--out", default=None,
                    help="default: review_findings.json next to the input")
    ap.add_argument("--strict", action="store_true",
                    help="exit 2 when the review has any fail finding")
    args = ap.parse_args()

    src = pathlib.Path(args.review)
    try:
        payload = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: cannot read {src}: {exc}", file=sys.stderr)
        return 1

    normalised, errors, notes = validate(payload)
    if errors:
        print(f"review: {src}")
        for err in errors:
            print(f"  [invalid] {err}")
        print("-> schema FAIL")
        return 1

    out = pathlib.Path(args.out) if args.out else src.with_name("review_findings.json")
    normalised["source"] = str(src.resolve())
    out.write_text(json.dumps(normalised, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")

    counts = normalised["counts"]
    print(f"review: {src}")
    print(f"verdict: {normalised['verdict']} "
          f"(declared {normalised['declared_verdict']})")
    if normalised["scores"]:
        print("scores: " + ", ".join(f"{k}={v}" for k, v in normalised["scores"].items()))
    print(f"findings: {counts['fail']} fail, {counts['warn']} warn, "
          f"{counts['info']} info")
    for x in normalised["findings"]:
        print(f"  [{x['severity'].upper()}] {x['id']} {x['dimension']}: {x['message']}")
    for note in notes:
        print(f"  note: {note}")
    print(f"-> {out}")
    if args.strict and counts["fail"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())