#!/usr/bin/env python3
"""Search the domain taxonomy and curated case index.

    python case_search.py --domain seismology
    python case_search.py --subtype focal_mechanism --format meca
    python case_search.py --query 波形 --limit 3
    python case_search.py --show seismology_global
    python case_search.py --validate

The case index is retrieval metadata, not a replacement for route.py.  A hit
returns the closest working example/template plus the guide files to read.
"""
import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
SKILL_ROOT = HERE.parent
SKILLS_ROOT = HERE.parents[1]
TAXONOMY = SKILL_ROOT / "references" / "domain-taxonomy.json"
CASES = SKILL_ROOT / "references" / "case-index.json"
PATTERNS = SKILL_ROOT / "references" / "pattern-catalog.json"
FORMATS = SKILLS_ROOT / "gmt_plot-plot" / "references" / "format-contracts" / "contracts.json"


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def taxonomy_maps(data):
    level1 = {}
    level2 = {}
    for item in data.get("level1", []):
        level1[item["id"]] = item
        for subtype in item.get("level2", []):
            level2[subtype["id"]] = {**subtype, "level1": item["id"]}
    return level1, level2


def validate():
    taxonomy = load_json(TAXONOMY)
    cases = load_json(CASES).get("cases", [])
    patterns = {item["id"] for item in load_json(PATTERNS).get("patterns", [])}
    formats = {item["id"] for item in load_json(FORMATS).get("contracts", [])}
    level1, level2 = taxonomy_maps(taxonomy)
    errors = []
    seen = set()

    for domain in level1:
        if not level1[domain].get("level2"):
            errors.append(f"{domain}: no level2 entries")
    for subtype, meta in level2.items():
        for pattern in meta.get("patterns", []):
            if pattern not in patterns:
                errors.append(f"{subtype}: unknown pattern {pattern}")
        for fmt in meta.get("formats", []):
            if fmt not in formats:
                errors.append(f"{subtype}: unknown format {fmt}")

    for case in cases:
        cid = case.get("id", "<missing id>")
        if cid in seen:
            errors.append(f"{cid}: duplicate case id")
        seen.add(cid)
        for domain in case.get("domain", []):
            if domain not in level1:
                errors.append(f"{cid}: unknown domain {domain}")
        for subtype in case.get("subtype", []):
            if subtype not in level2:
                errors.append(f"{cid}: unknown subtype {subtype}")
        if case.get("pattern_id") not in patterns:
            errors.append(f"{cid}: unknown pattern {case.get('pattern_id')}")
        for fmt in case.get("formats", []):
            if fmt not in formats:
                errors.append(f"{cid}: unknown format {fmt}")
        source = case.get("source", {}).get("path")
        if source and not (SKILLS_ROOT / source).is_file():
            errors.append(f"{cid}: missing source {source}")
        for path in case.get("read", []):
            if not (SKILLS_ROOT / path).is_file():
                errors.append(f"{cid}: missing read path {path}")
    return errors, taxonomy, cases, level1, level2


def score_case(case, args, level2):
    if args.domain and args.domain not in case.get("domain", []):
        return None
    if args.subtype and args.subtype not in case.get("subtype", []):
        return None
    if args.pattern and args.pattern != case.get("pattern_id"):
        return None
    if args.format and args.format not in case.get("formats", []):
        return None

    score = 0.0
    if args.domain and args.domain in case.get("domain", []):
        score += 8
    if args.subtype and args.subtype in case.get("subtype", []):
        score += 6
    if args.pattern and args.pattern == case.get("pattern_id"):
        score += 4
    if args.format and args.format in case.get("formats", []):
        score += 3
    terms = [term.lower() for term in (args.query or "").split() if term.strip()]
    haystack = " ".join([
        case.get("title", ""), case.get("summary", ""),
        " ".join(case.get("tags", [])),
        " ".join(case.get("subtype", [])),
        " ".join(level2.get(item, {}).get("label", "") for item in case.get("subtype", [])),
    ]).lower()
    text_score = sum(2 for term in terms if term in haystack)
    if terms and text_score == 0:
        return None
    score += text_score
    status_bonus = {"verified": 2.0, "template": 1.0, "guide": 0.5}.get(case.get("status"), 0)
    score += status_bonus + float(case.get("quality", 0)) / 5
    return score


def compact(case, level1, level2):
    domains = [level1[item]["label"] for item in case.get("domain", []) if item in level1]
    subtypes = [level2[item]["label"] for item in case.get("subtype", []) if item in level2]
    return {
        "id": case["id"],
        "title": case["title"],
        "summary": case["summary"],
        "domain": domains,
        "subtype": subtypes,
        "pattern_id": case["pattern_id"],
        "formats": case["formats"],
        "difficulty": case["difficulty"],
        "status": case["status"],
        "quality": case["quality"],
        "source": case["source"],
        "read": case["read"],
        "tags": case.get("tags", []),
    }


def print_case(case, level1, level2):
    item = compact(case, level1, level2)
    print(f"{item['id']}: {item['title']}")
    print(f"  domain: {' / '.join(item['domain'])}")
    print(f"  subtype: {' / '.join(item['subtype'])}")
    print(f"  pattern: {item['pattern_id']}  formats: {', '.join(item['formats'])}")
    print(f"  status: {item['status']}  difficulty: {item['difficulty']}  quality: {item['quality']}")
    print(f"  summary: {item['summary']}")
    print(f"  source: {item['source']['kind']} {item['source']['path']}")
    for path in item["read"]:
        print(f"  read: {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--domain", help="level-1 domain id")
    ap.add_argument("--subtype", help="level-2 subtype id")
    ap.add_argument("--pattern", help="pattern-catalog id")
    ap.add_argument("--format", help="format-contract id")
    ap.add_argument("--query", help="free-text query")
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--show", metavar="CASE_ID", help="show one case in full")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--validate", action="store_true")
    args = ap.parse_args()

    errors, taxonomy, cases, level1, level2 = validate()
    if errors:
        for error in errors:
            print(f"FAIL {error}", file=sys.stderr)
        return 1
    if args.validate:
        print(f"PASS case index: {len(cases)} cases, {len(level1)} domains, {len(level2)} subtypes")
        return 0
    if args.show:
        for case in cases:
            if case["id"] == args.show:
                if args.json:
                    print(json.dumps(compact(case, level1, level2), ensure_ascii=False, indent=2))
                else:
                    print_case(case, level1, level2)
                return 0
        print(f"unknown case: {args.show}", file=sys.stderr)
        return 2

    scored = []
    for case in cases:
        value = score_case(case, args, level2)
        if value is not None:
            scored.append((value, case))
    scored.sort(key=lambda item: (-item[0], item[1]["id"]))
    results = [compact(case, level1, level2) for _, case in scored[:max(1, args.limit)]]
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0
    if not results:
        print("no matching case", file=sys.stderr)
        return 2
    for index, item in enumerate(results, 1):
        print(f"[{index}] {item['id']}: {item['title']}")
        print(f"    {item['summary']}")
        print(f"    pattern={item['pattern_id']} formats={','.join(item['formats'])} source={item['source']['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
