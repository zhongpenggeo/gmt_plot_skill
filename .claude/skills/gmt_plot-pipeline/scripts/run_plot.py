#!/usr/bin/env python3
"""Run an editable PyGMT script with render-time stderr captured.

    python run_plot.py --workdir . --script build/plot.py --plan plan.json

PyGMT's default verbose level is ``warning``; GMT warnings go to stderr and do
not raise.  Running through this wrapper sets ``GMT_VERBOSE=d`` *and* calls
``pygmt.config(GMT_VERBOSE="d")`` in the child process, because a plain
environment variable is not enough for a hand-written script that never calls
``pygmt.config`` itself.  The complete stderr stream is written to
``build/render.log``.  When a plan is available it immediately runs
``log_audit.py``, ``data_domain.py`` and ``semantic_audit.py`` so the evidence
exists before finalize/measure.
"""
import argparse
import os
import pathlib
import subprocess
import sys


SKILLS = pathlib.Path(__file__).resolve().parents[2]


def run(cmd, cwd, timeout=600):
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True,
                          timeout=timeout)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workdir", default=".")
    ap.add_argument("--script", default="build/plot.py")
    ap.add_argument("--plan", default="plan.json")
    ap.add_argument("--log", default="build/render.log")
    ap.add_argument("--timeout", type=int, default=600)
    args = ap.parse_args()

    wd = pathlib.Path(args.workdir).resolve()
    script = pathlib.Path(args.script)
    if not script.is_absolute():
        script = wd / script
    plan = pathlib.Path(args.plan)
    if not plan.is_absolute():
        plan = wd / plan
    log = pathlib.Path(args.log)
    if not log.is_absolute():
        log = wd / log
    if not script.exists():
        print(f"run_plot: script missing: {script}", file=sys.stderr)
        return 2

    log.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["GMT_VERBOSE"] = "d"
    env["GMT_PLOT_AUDIT"] = "1"
    bootstrap = (
        "import runpy, sys\n"
        "import pygmt\n"
        "pygmt.config(GMT_VERBOSE='d')\n"
        "sys.argv = [sys.argv[1]]\n"
        "runpy.run_path(sys.argv[0], run_name='__main__')\n"
    )
    try:
        proc = subprocess.run([sys.executable, "-c", bootstrap, str(script)],
                              cwd=str(wd),
                              capture_output=True, text=True,
                              timeout=args.timeout, env=env)
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        log.write_text(stdout + "\n" + stderr)
        print(f"run_plot: timeout {args.timeout}s; read {log}", file=sys.stderr)
        return 1

    log.write_text((proc.stdout or "") + "\n" + (proc.stderr or ""))
    if proc.stdout:
        print(proc.stdout[-3000:])
    if proc.returncode:
        print((proc.stderr or "")[-3000:], file=sys.stderr)
        print(f"run_plot: exit {proc.returncode}; full stderr in {log}",
              file=sys.stderr)
        return proc.returncode

    if plan.exists():
        audit = (SKILLS / "gmt_plot-verify" / "scripts" / "log_audit.py")
        if audit.exists():
            result = run([sys.executable, str(audit), "--log", str(log),
                          "--plan", str(plan), "--out",
                          str(log.with_name("log_audit.json"))], wd)
            print(result.stdout.strip() or "log audit: no output")
            if result.returncode not in (0, 1):
                print((result.stderr or "").strip()[-1000:], file=sys.stderr)

        domain = (SKILLS / "gmt_plot-verify" / "scripts" / "data_domain.py")
        if domain.exists():
            result = run([sys.executable, str(domain), "--plan", str(plan),
                          "--out", str(log.with_name("domain_audit.json"))], wd)
            print(result.stdout.strip() or "data domain: no output")
            if result.returncode:
                print((result.stderr or "").strip()[-1000:], file=sys.stderr)

        semantic = (SKILLS / "gmt_plot-verify" / "scripts" / "semantic_audit.py")
        manifest = log.with_name("manifest.json")
        if semantic.exists() and manifest.exists():
            result = run([sys.executable, str(semantic), "--workdir", str(wd),
                          "--plan", str(plan), "--manifest", str(manifest),
                          "--log", str(log), "--out",
                          str(log.with_name("semantic_audit.json"))], wd)
            print(result.stdout.strip() or "semantic audit: no output")
            if result.returncode not in (0, 1):
                print((result.stderr or "").strip()[-1000:], file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
