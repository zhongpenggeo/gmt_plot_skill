#!/usr/bin/env python3
"""Audit a render's stderr log against plan.json.

    python log_audit.py --log build/render.log --plan plan.json \
                        --out build/log_audit.json

PyGMT/GMT warnings normally go to stderr without raising.  With
``GMT_VERBOSE=d`` the same stream contains ``GMT_Call_Command string: ...``,
which is the actual command GMT executed.  This module captures that truth,
removes duplicate warnings, and compares -R/-J/-C/-B with values declared in
the plan.  Mismatches are evidence, not a re-implementation of the renderer.
"""
import argparse
import hashlib
import json
import pathlib
import re
import shlex
import sys


OPTION_KEYS = ("R", "J", "C", "B")
COMMAND_RE = re.compile(r"GMT_Call_Command string:\s*(gmt\s+.+)$")
MODULE_RE = re.compile(r"^([A-Za-z0-9_]+) \[(WARNING|ERROR|DEBUG)\]")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _walk_layers(container):
    if not isinstance(container, dict):
        return
    for layer in container.get("layers") or []:
        if not isinstance(layer, dict):
            continue
        yield layer
        if layer.get("type") == "subplot":
            for panel in layer.get("panels") or []:
                if isinstance(panel, dict) and isinstance(panel.get("layer"), dict):
                    yield from _walk_layers({"layers": [panel["layer"]]})
    for element in container.get("elements") or []:
        if isinstance(element, dict) and element.get("type") == "inset":
            yield from _walk_layers(element)


def _region(value):
    if isinstance(value, str):
        value = value[2:] if value.startswith("-R") else value
        parts = [p for p in re.split(r"[/,]", value) if p]
    elif isinstance(value, (list, tuple)):
        parts = value
    else:
        return None
    try:
        nums = [float(v) for v in parts]
    except (TypeError, ValueError):
        return None
    return "/".join(f"{v:g}" for v in nums)


def _projection(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[2:] if value.startswith("-J") else value


def _frame_matches(value, allowed, command):
    """Match a parsed -B value against plan frames.

    GMT's debug line does not quote values containing spaces, so shlex turns
    ``-Baf+lElevation (m)`` into ``-Baf+lElevation``.  Prefer the full
    plan-derived token in the raw command; this still rejects a truncated
    title that the renderer actually emitted.
    """
    for expected in allowed:
        if value.casefold() == expected.casefold():
            return True
        pattern = (r'-B["\']?' + re.escape(expected)
                   + r'(?=$|[\s"\'])')
        if re.search(pattern, command):
            return True
    return False


def _frame_tokens(value):
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, (list, tuple)):
        values = [v for v in value if isinstance(v, str)]
    else:
        return []
    mods = [v for v in values if v.startswith("+")]
    axes = [v for v in values if not v.startswith("+")]
    if mods:
        if axes:
            axes[-1] += "".join(mods)
        else:
            axes = ["".join(mods)]
    out = []
    for item in axes:
        out.extend(token for token in re.split(r"(?=-B)", item) if token)
    return [token.lstrip("-B") for token in out]


def _cpt_values(value, layer_id=None):
    out = set()
    if isinstance(value, str):
        text = value.strip()
        if not any(ch.isspace() for ch in text):
            out.add(pathlib.Path(text).name)
            out.add(text)
    elif isinstance(value, dict):
        base = value.get("base")
        if isinstance(base, str) and base.strip():
            out.add(pathlib.Path(base.strip()).name)
            out.add(base.strip())
    if layer_id:
        # The renderer materialises every CPT dict/name as <element-id>.cpt.
        out.add(f"{layer_id}.cpt")
    return out


def expected_options(plan):
    """Collect plan-declared values.  This intentionally does not import the
    renderer, so a renderer bug cannot make its own bad value look expected."""
    regions, projections, cpts, frames = set(), set(), set(), set()
    m = plan.get("map") or {}
    if isinstance(m, dict):
        reg = _region(m.get("region"))
        if reg:
            regions.add(reg)
        proj = _projection(m.get("projection"))
        if proj:
            projections.add(proj)
        frame_cm = m.get("frame_cm")
        if (isinstance(frame_cm, (list, tuple)) and len(frame_cm) == 2
                and all(isinstance(value, (int, float)) for value in frame_cm)):
            fw, fh = (float(value) for value in frame_cm)
            if fw > 0 and fh > 0:
                # Text and other page-furniture helpers use plot coordinates
                # (-JX...) over the map frame box, not the map projection.
                regions.add(_region([0, fw, 0, fh]))
                projections.add(f"X{fw:g}c/{fh:g}c")
                panels = (plan.get("layout") or {}).get("panels") or {}
                if isinstance(panels, dict):
                    rows = panels.get("rows", 1)
                    cols = panels.get("cols", 1)
                    gaps = panels.get("gap_cm", 0)
                    if isinstance(gaps, (list, tuple)) and len(gaps) >= 2:
                        gap_x, gap_y = float(gaps[0]), float(gaps[1])
                    elif isinstance(gaps, (int, float)):
                        gap_x = gap_y = float(gaps)
                    else:
                        gap_x = gap_y = 0.0
                    if (isinstance(rows, int) and isinstance(cols, int)
                            and rows > 0 and cols > 0):
                        total_w = cols * fw + max(cols - 1, 0) * gap_x
                        total_h = rows * fh + max(rows - 1, 0) * gap_y
                        regions.add(_region([0, total_w, 0, total_h]))
                        projections.add(f"X{total_w:g}c/{total_h:g}c")
        frames.update(_frame_tokens(m.get("frame") or ["af", "WSne"]))
    for layer in _walk_layers(plan):
        lid = layer.get("id")
        reg = _region(layer.get("region") or m.get("region"))
        if reg:
            regions.add(reg)
        proj = _projection(layer.get("projection") or m.get("projection"))
        if proj:
            projections.add(proj)
        kind = layer.get("type")
        if kind in {"grdimage", "grdview", "plot3d"}:
            cpts.update(_cpt_values(layer.get("cmap"), lid))
        elif kind == "categorical":
            cpts.update(_cpt_values(layer.get("cpt"), lid))
        if kind in {"grdview", "plot3d"}:
            zrange = layer.get("zrange")
            if isinstance(zrange, (list, tuple)) and len(zrange) == 2:
                reg3 = _region(list(m.get("region", [])) + list(zrange))
                if reg3:
                    regions.add(reg3)
        frames.update(_frame_tokens(layer.get("frame") or []))
    for element in plan.get("elements") or []:
        if not isinstance(element, dict) or not element.get("on", True):
            continue
        if element.get("type") == "colorbar":
            cpts.update(_cpt_values(element.get("cpt"), element.get("id")))
            bar_frame = element.get("frame")
            if not bar_frame and element.get("label"):
                bar_frame = [f"af+l{element['label']}"]
            frames.update(_frame_tokens(bar_frame or ["af"]))
        elif element.get("type") == "inset":
            reg = _region(element.get("region"))
            if reg:
                regions.add(reg)
            proj = _projection(element.get("projection"))
            if proj:
                projections.add(proj)
    return {"R": regions, "J": projections, "C": cpts, "B": frames}


def _options(tokens):
    result = {"R": [], "J": [], "C": [], "B": []}
    for token in tokens:
        for key in OPTION_KEYS:
            if token.startswith("-" + key) and len(token) > 2:
                result[key].append(token[2:])
    return result


def parse_log(text):
    commands, warnings, errors = [], [], []
    seen = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        match = COMMAND_RE.search(line)
        if match:
            command = match.group(1).strip()
            try:
                tokens = shlex.split(command)
            except ValueError:
                tokens = command.split()
            module = tokens[1] if len(tokens) > 1 else ""
            if module in {"figure", "end"}:
                continue
            context_match = MODULE_RE.match(line)
            commands.append({"line": lineno, "module": module,
                             "context": context_match.group(1)
                             if context_match else "",
                             "command": command,
                             "options": _options(tokens)})
            continue
        if "GMT_ARG_IS_NULL" in line:
            continue
        is_warning = ("[WARNING]" in line or "WARNING:" in line
                      or re.search(r"\bWarning:", line) is not None)
        is_error = "[ERROR]" in line or "Error returned from GMT API" in line
        if not (is_warning or is_error):
            continue
        mod = MODULE_RE.match(line)
        module = mod.group(1) if mod else ""
        source = ("psconvert" if module == "psconvert" or "Ghostscript" in line
                  else "gmt")
        message = line.strip()
        key = (is_error, source, module, message)
        if key in seen:
            seen[key]["count"] += 1
            seen[key]["last_line"] = lineno
            continue
        entry = {"source": source, "module": module, "message": message,
                 "count": 1, "first_line": lineno, "last_line": lineno}
        seen[key] = entry
        (errors if is_error else warnings).append(entry)
    return commands, warnings, errors


def compare_commands(commands, expected, plan):
    """Compare each actual option with plan-declared values.

    Exact per-layer ordering is intentionally avoided here: PyGMT may emit
    helper modules (legend/inset/subplot) in a different order.  Membership in
    the plan-derived set still catches a script that uses a stale region,
    projection, CPT, or frame.  Reduced modes are recorded explicitly.
    """
    mismatches = []
    m = plan.get("map") or {}
    oblique = (m.get("oblique") or str(m.get("projection") or "").startswith("Oa")
               or str(m.get("projection") or "").startswith("OA"))
    three_d = bool(m.get("perspective")) or any(
        layer.get("type") in {"grdview", "plot3d"} for layer in _walk_layers(plan))
    reduced = oblique or three_d
    cpt_modules = {"makecpt", "grdimage", "grdview", "plot", "plot3d",
                   "colorbar"}
    for command in commands:
        module = command["module"]
        if module in {"figure", "psconvert"}:
            keys = []
        else:
            keys = ["B"]
            if module in cpt_modules:
                keys.append("C")
            # Legend internals use a local inch coordinate system, unrelated
            # to the map region/projection.
            if not reduced and command.get("context") != "legend":
                keys.extend(["R", "J"])
        for key in keys:
            for value in command["options"].get(key, []):
                allowed = expected.get(key, set())
                if key == "R":
                    canon = _region(value)
                elif key == "J":
                    canon = _projection(value)
                elif key == "C":
                    canon = pathlib.Path(value).name
                else:
                    canon = value.lstrip("-B")
                if key == "B":
                    ok = _frame_matches(canon, allowed, command["command"])
                else:
                    ok = (canon in allowed if canon is not None else False)
                if key == "C" and not ok:
                    ok = ok or value in allowed or pathlib.Path(value).name in allowed
                if not ok:
                    mismatches.append({
                        "module": module, "option": "-" + key,
                        "observed": value, "allowed": sorted(allowed),
                        "line": command["line"],
                    })
    return mismatches, ("reduced (oblique/3D)" if reduced else "full")


def audit(log_path, plan_path, out_path=None):
    log_path = pathlib.Path(log_path)
    plan_path = pathlib.Path(plan_path)
    text = log_path.read_text(errors="replace")
    plan = json.loads(plan_path.read_text())
    commands, warnings, errors = parse_log(text)
    mismatches, compare_mode = compare_commands(commands, expected_options(plan), plan)
    result = {
        "schema_version": 1,
        "render_log": str(log_path),
        "render_log_sha256": sha256(log_path),
        "plan_sha256": sha256(plan_path),
        "line_count": len(text.splitlines()),
        "commands": commands,
        "warnings": warnings,
        "errors": errors,
        "mismatches": mismatches,
        "command_compare": compare_mode,
        "summary": {"commands": len(commands), "warnings": len(warnings),
                    "errors": len(errors), "mismatches": len(mismatches)},
    }
    if out_path:
        pathlib.Path(out_path).write_text(json.dumps(
            result, ensure_ascii=False, indent=2))
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--log", default="build/render.log")
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", default="build/log_audit.json")
    args = ap.parse_args()
    try:
        result = audit(args.log, args.plan, args.out)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    summary = result["summary"]
    print("log audit: {commands} commands, {warnings} warnings, "
          "{errors} errors, {mismatches} mismatches".format(**summary))
    return 1 if summary["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
