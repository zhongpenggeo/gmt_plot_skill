#!/usr/bin/env python3
"""Run every plan in test/ through the real skill scripts and report.

    python test/run_all.py [--only NAME] [--verbose]

Each case directory holds:
    plan.json      the plan an agent would produce from the request
    expect.json    what the current plugin should do with it
    prepare.py     optional fixture builder (synthetic grids, data files)
    build/         output (gitignored)

Stages, all via subprocess against .claude/skills/*/scripts (no copies):
    1. preflight.py   arithmetic gate       -> exit 0 / 1
    2. render_figure.py  plan -> PDF+steps  -> ok / unsupported / error
    3. measure.py     PDF vs plan           -> defects.json

A case passes when every stage matches expect.json.  `render: unsupported`
marks a known gap: the plan is valid, the renderer has no branch for it yet.
When the gap is closed the case fails until expect.json is updated, which is
the point -- the test pins today's capability, it does not hide it.
"""
import argparse
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
SKILLS = HERE.parents[0] / ".claude" / "skills"
PREFLIGHT = SKILLS / "gmt_plot-plan" / "scripts" / "preflight.py"
RENDER = SKILLS / "gmt_plot-plot" / "scripts" / "render_figure.py"
MEASURE = SKILLS / "gmt_plot-verify" / "scripts" / "measure.py"


def run(cmd, cwd):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def one(case, verbose):
    exp = json.loads((case / "expect.json").read_text())
    build = case / "build"
    build.mkdir(exist_ok=True)
    row = {"case": case.name, "notes": [], "ok": True}

    if (case / "prepare.py").exists():
        code, out = run([sys.executable, str(case / "prepare.py")], case)
        if code != 0:
            row.update(ok=False, notes=[*row["notes"], "prepare failed"])
            if verbose:
                print(out)
            return row

    code, out = run([sys.executable, str(PREFLIGHT), "plan.json"], case)
    got = "ok" if code == 0 else "fail"
    row["preflight"] = got
    if exp.get("preflight", "ok") != got:
        row.update(ok=False, notes=[*row["notes"], f"preflight expected {exp.get('preflight')}"])
        if verbose:
            print(out)

    code, out = run([sys.executable, str(RENDER), "plan.json", "--outdir", "build"], case)
    if code == 0:
        row["render"] = "ok"
    elif "unsupported" in out:
        row["render"] = "unsupported"
    else:
        row["render"] = "error"
        row.update(ok=False, notes=[*row["notes"], "render crashed"])
        if verbose:
            print(out[-1500:])

    if row["render"] == "ok":
        # The generated script must be runnable on its own: it is the file the
        # user edits.  Re-running it also proves it does not depend on the
        # renderer's process state.
        script = build / "gmt_plot.py"
        if not script.exists():
            row.update(ok=False, notes=[*row["notes"], "no build/gmt_plot.py"])
        else:
            code, out = run([sys.executable, str(script)], case)
            if code != 0:
                row.update(ok=False, notes=[*row["notes"], "generated script failed standalone"])
                if verbose:
                    print(out[-1000:])

        code, out = run([sys.executable, str(MEASURE), "--manifest", "build/manifest.json",
                         "--out", "build/defects.json"], case)
        defects = json.loads((build / "defects.json").read_text())
        fails = [d for d in defects["defects"] if d["severity"] == "FAIL"]
        warns = sorted({d["rule"] for d in defects["defects"] if d["severity"] == "WARN"})
        row["measure"] = f"{len(fails)}F/{len(warns)}W"
        if len(fails) != exp.get("measure_fail", 0):
            row.update(ok=False, notes=[*row["notes"], f"{len(fails)} FAIL 条不匹配预期"])
            if verbose:
                print(out)
        if warns != sorted(exp.get("measure_warn_rules", [])):
            row.update(ok=False, notes=[*row["notes"], f"WARN 规则集 {warns} 与预期不同"])
    elif exp.get("render") != "unsupported":
        row.update(ok=False, notes=[*row["notes"], f"render {row['render']}，预期 ok"])

    if row["render"] == "unsupported" and exp.get("render") != "unsupported":
        row.update(ok=False, notes=[*row["notes"], "渲染器不支持，但 expect 没标注"])

    if exp.get("gap"):
        row["notes"].append(exp["gap"])
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", action="append", help="case name (repeatable)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    cases = sorted(p.parent for p in HERE.glob("*/plan.json"))
    if args.only:
        cases = [c for c in cases if c.name in args.only]
    if not cases:
        print("no cases found")
        return 1

    rows = [one(c, args.verbose) for c in cases]

    print(f"{'case':24s} {'preflight':10s} {'render':12s} {'measure':8s} result")
    print("-" * 78)
    for r in rows:
        print(f"{r['case']:24s} {r.get('preflight','-'):10s} {r.get('render','-'):12s} "
              f"{r.get('measure','-'):8s} {'PASS' if r['ok'] else 'FAIL'}")
        for n in r["notes"]:
            print(f"{'':24s} └ {n}")

    bad = [r for r in rows if not r["ok"]]
    gaps = [r for r in rows if r.get("render") == "unsupported"]
    print(f"\n{len(rows) - len(bad)}/{len(rows)} cases match expectations, "
          f"{len(gaps)} known gap(s)")

    # Contract guards (plain frame / auto page / CJK preflight / previews).
    code2, out2 = run([sys.executable, str(HERE / "check_contract.py")], HERE)
    print(f"contract:      {'PASS' if code2 == 0 else 'FAIL'}")
    if code2 != 0 and args.verbose:
        print(out2)

    # The plan skill ships read-only copies of these plans; keep them honest.
    code, out = run([sys.executable, str(HERE / "check_examples.py")], HERE)
    line = out.strip().splitlines()[-1] if out.strip() else "check failed"
    print(f"plan examples: {'PASS' if code == 0 else 'FAIL'}  ({line})")
    if code != 0 and args.verbose:
        print(out)

    # Design priors (R21-R23): projection / CPT / log-axis decision tables.
    code3, out3 = run([sys.executable, str(HERE / "check_prior.py")], HERE)
    last3 = out3.strip().splitlines()[-1] if out3.strip() else "FAIL check failed"
    if last3.startswith("priors: "):
        last3 = last3[len("priors: "):]
    print(f"priors:        {last3}")
    if code3 != 0 and args.verbose:
        print(out3)

    # Doc <-> checker consistency (colorbar intervals in layout-guide).
    code4, out4 = run([sys.executable, str(HERE / "check_docs.py")], HERE)
    last4 = out4.strip().splitlines()[-1] if out4.strip() else "FAIL check failed"
    if last4.startswith("docs: "):
        last4 = last4[len("docs: "):]
    print(f"docs:          {last4}")
    if code4 != 0 and args.verbose:
        print(out4)

    # Skill packaging convention (kebab name, size, allowed keys).
    code5, out5 = run([sys.executable, str(HERE / "check_skills.py")], HERE)
    last5 = out5.strip().splitlines()[-1] if out5.strip() else "FAIL check failed"
    if last5.startswith("skills: "):
        last5 = last5[len("skills: "):]
    print(f"skills:        {last5}")
    if code5 != 0 and args.verbose:
        print(out5)
    return 0 if (not bad and code == 0 and code2 == 0 and code3 == 0
                 and code4 == 0 and code5 == 0) else 1


if __name__ == "__main__":
    sys.exit(main())