#!/usr/bin/env python3
"""Static and optional smoke checks for a PyGMT plot script.

    python check_script.py build/plot.py [--plan plan.json] [--base DIR]
                             [--smoke] [--strict]

The static pass never executes user code.  It catches the failures that are
cheap to miss before a multi-minute render: syntax errors, calls to PyGMT APIs
that do not exist (notably ``fig.makecpt``), duplicate ``no_clip`` forwarding,
subplot use without ``set_panel``, bare ``t...`` frame titles, and missing
local CPT files.  ``--smoke`` runs only literal frame/CPT/legend values in a
temporary directory; it does not execute the script itself.

Exit code: 0 = no FAIL, 1 = at least one FAIL, 2 = usage/input error.
WARN items change the exit code only with ``--strict``.
"""
import argparse
import ast
import json
import pathlib
import re
import subprocess
import sys
import tempfile


class Item:
    def __init__(self, level, rule, message, observed=None):
        self.level = level
        self.rule = rule
        self.message = message
        self.observed = observed

    def as_dict(self):
        return {"level": self.level, "rule": self.rule,
                "message": self.message, "observed": self.observed}


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, rule, message, observed=None):
        self.items.append(Item(level, rule, message, observed))

    def extend(self, other):
        self.items.extend(other.items)

    def fails(self):
        return [x for x in self.items if x.level == "FAIL"]


def _const(node):
    if isinstance(node, ast.Constant):
        return node.value
    return None


def _const_value(node):
    value = _const(node)
    if value is not None:
        return value
    if isinstance(node, (ast.List, ast.Tuple)):
        values = [_const_value(item) for item in node.elts]
        if all(value is not None for value in values):
            return values
    return None


def _call_name(call):
    if not isinstance(call, ast.Call):
        return ""
    func = call.func
    if isinstance(func, ast.Attribute):
        base = func.value
        if isinstance(base, ast.Name):
            return f"{base.id}.{func.attr}"
        if isinstance(base, ast.Attribute):
            if isinstance(base.value, ast.Name):
                return f"{base.value.id}.{base.attr}.{func.attr}"
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _kw(call, name):
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _looks_like_path(value):
    return (any(ch.isspace() for ch in value)
            or "/" in value or "\\" in value
            or pathlib.Path(value).suffix.lower() in {".cpt", ".txt"})


def _resolve(base, value):
    path = pathlib.Path(value)
    return path if path.is_absolute() else pathlib.Path(base) / path


def _check_frame_value(value, rule, report, where):
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, list):
        values = value
    else:
        return
    for item in values:
        if not isinstance(item, str) or not item.strip():
            report.add("FAIL", rule,
                       f"{where}: frame 项必须是非空字符串", item)
            continue
        token = item.strip()
        if re.match(r"^t(?:$|\s|[^+])", token):
            report.add("FAIL", rule,
                       f"{where}: frame 项 {item!r} 是裸标题；应写 +{token} "
                       "或并入合法轴项", item)


def _check_cpt_literal(value, base, report, where):
    if not isinstance(value, str) or not value.strip():
        return
    text = value.strip()
    if not _looks_like_path(text):
        return
    path = _resolve(base, text)
    if not path.exists() or not path.is_file() or path.stat().st_size == 0:
        report.add("FAIL", "S5", f"{where}: CPT/CMAP 本地文件不存在或为空",
                   str(path))


def _frame_normalize(frame):
    if isinstance(frame, str):
        return [frame]
    frame = list(frame)
    mods = [item for item in frame if item.startswith("+")]
    axes = [item for item in frame if not item.startswith("+")]
    if mods:
        if axes:
            axes[-1] += "".join(mods)
        else:
            axes = ["".join(mods)]
    return axes


def _run_gmt(args, input_text=None):
    return subprocess.run(["gmt", *args], input=input_text, text=True,
                          capture_output=True)


def _smoke_frames(frames, report):
    for frame, line in frames:
        tokens = _frame_normalize(frame)
        if not tokens:
            continue
        common = ["-R0/1/0/1", "-JX4c/3c", "-P"]
        # Classic module names work in both classic and modern PyGMT sessions;
        # some conda builds do not expose the ``basemap`` alias to the CLI.
        cmd = ["psbasemap", *common]
        for token in tokens:
            cmd.extend(["-B" + token])
        proc = _run_gmt(cmd)
        # z-axis frame tokens need a 3-D basemap; retry before calling it bad.
        if proc.returncode and any("z" in str(token).lower() for token in tokens):
            cmd3 = ["psbasemap", "-R0/1/0/1/0/1", "-JX4c/3c/3c", "-P"]
            for token in tokens:
                cmd3.extend(["-B" + token])
            proc = _run_gmt(cmd3)
        text = (proc.stderr or "") + (proc.stdout or "")
        if proc.returncode or "[ERROR]" in text:
            report.add("FAIL", "S6",
                       f"line {line}: GMT 拒绝 frame={frame!r}", text[-500:])
        elif "[WARNING]" in text or "Warning:" in text:
            report.add("WARN", "S6",
                       f"line {line}: frame={frame!r} 触发 GMT 警告", text[-500:])


def _smoke_makecpt(calls, base, report):
    for call, line in calls:
        cmap = _const_value(_kw(call, "cmap"))
        series = _const_value(_kw(call, "series"))
        continuous = _const_value(_kw(call, "continuous"))
        reverse = _const_value(_kw(call, "reverse"))
        if cmap is None or series is None:
            continue
        args = ["makecpt", "-C" + str(cmap), "-T" + "/".join(str(x) for x in series)]
        if continuous is True:
            args.append("-Z")
        if reverse is True:
            args.append("-I")
        proc = _run_gmt(args)
        text = (proc.stderr or "") + (proc.stdout or "")
        if proc.returncode or "[ERROR]" in text:
            report.add("FAIL", "S7",
                       f"line {line}: GMT 拒绝 makecpt cmap={cmap!r} series={series!r}",
                       text[-500:])
        elif "[WARNING]" in text or "Warning:" in text:
            report.add("WARN", "S7",
                       f"line {line}: makecpt 触发 GMT 警告", text[-500:])


def _legend_spec_node(call):
    node = _kw(call, "spec")
    if isinstance(node, ast.Call) and _call_name(node) in {"io.StringIO", "StringIO"}:
        if node.args:
            return _const_value(node.args[0])
    return _const_value(node)


def _smoke_legend(calls, report):
    for call, line in calls:
        spec = _legend_spec_node(call)
        if not isinstance(spec, str) or not spec.strip():
            continue
        with tempfile.TemporaryDirectory(prefix="gmt-legend-smoke-") as td:
            root = pathlib.Path(td)
            spec_file = root / "legend.txt"
            spec_file.write_text(spec)
            args = ["pslegend", str(spec_file), "-R0/10/0/10", "-JX4c/3c",
                    "-DjTL+w4c", "-P"]
            proc = _run_gmt(args)
            text = (proc.stderr or "") + (proc.stdout or "")
            if proc.returncode or "[ERROR]" in text:
                report.add("FAIL", "S8",
                           f"line {line}: GMT 拒绝 legend spec", text[-500:])
            elif "[WARNING]" in text or "Warning:" in text:
                report.add("WARN", "S8",
                           f"line {line}: legend spec 触发 GMT 警告", text[-500:])


def static_check(path, base):
    report = Report()
    text = pathlib.Path(path).read_text()
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        report.add("FAIL", "S1", f"Python 语法错误: {exc}", str(exc))
        return report, [], [], []

    calls = [(node, node.lineno) for node in ast.walk(tree)
             if isinstance(node, ast.Call)]
    for call, line in calls:
        name = _call_name(call)
        if name in {"fig.makecpt", "pygmt.Figure.makecpt"}:
            report.add("FAIL", "S2",
                       f"line {line}: PyGMT 没有 {name}；应调用 pygmt.makecpt(...)",
                       name)
        if name in {"pygmt.colorbar", "pygmt.legend", "pygmt.text"}:
            report.add("FAIL", "S2",
                       f"line {line}: {name} 不是 PyGMT 顶层 API；应调用 fig.{name.split('.')[-1]}(...)",
                       name)
        keyword_names = [kw.arg for kw in call.keywords]
        if "no_clip" in keyword_names and None in keyword_names:
            report.add("WARN", "S4",
                       f"line {line}: no_clip 显式值可能与 **kwargs 重复转发；"
                       "用 kw.setdefault('no_clip', True)", name or "call")
        frame = _kw(call, "frame")
        if frame is not None:
            value = _const_value(frame)
            if value is not None:
                _check_frame_value(value, "S3", report, f"line {line} {name}")
        for key in ("cmap", "cpt"):
            value = _const_value(_kw(call, key))
            if value is not None:
                _check_cpt_literal(value, base, report,
                                   f"line {line} {name}.{key}")

    subplot_calls = [call for call, _ in calls if _call_name(call) == "fig.subplot"]
    set_panel = any(_call_name(call) == "fig.set_panel" for call, _ in calls)
    if subplot_calls and not set_panel:
        report.add("WARN", "S9",
                   "使用了 fig.subplot 但未发现 fig.set_panel；面板可能落到 "
                   "No subplot information file", "fig.subplot")

    frames = []
    makecpt_calls = []
    legend_calls = []
    for call, line in calls:
        frame = _kw(call, "frame")
        if frame is not None:
            value = _const_value(frame)
            if value is not None:
                frames.append((value, line))
        name = _call_name(call)
        if name in {"pygmt.makecpt", "makecpt"}:
            makecpt_calls.append((call, line))
        if name in {"fig.legend", "legend"}:
            legend_calls.append((call, line))
    return report, frames, makecpt_calls, legend_calls


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("script", help="PyGMT script, usually build/plot.py")
    ap.add_argument("--plan", default=None,
                    help="plan.json; relative CPT paths resolve against its directory")
    ap.add_argument("--base", default=None,
                    help="base for relative paths (default: plan dir or script parent)")
    ap.add_argument("--smoke", action="store_true",
                    help="run literal frame/makecpt/legend values in a temp dir")
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 when WARN items are present")
    args = ap.parse_args()

    script = pathlib.Path(args.script)
    if not script.exists():
        print(f"ERROR: script not found: {script}", file=sys.stderr)
        return 2
    if args.plan:
        plan_path = pathlib.Path(args.plan)
        if not plan_path.exists():
            print(f"ERROR: plan not found: {plan_path}", file=sys.stderr)
            return 2
        base = plan_path.resolve().parent
    else:
        base = pathlib.Path(args.base).resolve() if args.base else script.resolve().parent

    report, frames, makecpt_calls, legend_calls = static_check(script, base)
    if args.smoke and not report.fails():
        _smoke_frames(frames, report)
        _smoke_makecpt(makecpt_calls, base, report)
        _smoke_legend(legend_calls, report)

    for item in report.items:
        print(f"[{item.level}] {item.rule}: {item.message}")
        if item.observed:
            print(f"       {str(item.observed)[-500:]}")
    fails = len(report.fails())
    warns = len([x for x in report.items if x.level == "WARN"])
    print(f"script: {fails} FAIL, {warns} WARN")
    return 1 if fails or (args.strict and warns) else 0


if __name__ == "__main__":
    sys.exit(main())
