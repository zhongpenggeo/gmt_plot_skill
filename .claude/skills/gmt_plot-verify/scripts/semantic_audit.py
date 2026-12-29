#!/usr/bin/env python3
"""Independent semantic audit for projection, colour bar, legend, and scale bar.

    python semantic_audit.py --workdir . --plan plan.json \
        --manifest build/manifest.json --log build/render.log \
        --out build/semantic_audit.json

This checker deliberately does not import ``render_figure.py``.  A renderer bug
must not be able to make its own output look expected.  The evidence comes from
three independent places:

* ``GMT_Call_Command string`` lines in ``render.log`` (actual commands);
* ``gmt mapproject -Ww/-Wh`` (projection geometry, not the PyGMT renderer);
* the generated CPT files and step PDFs (range, binding, legend text).

Scale bars are checked as commands only.  We do not infer a single physical
kilometre truth from a projection whose scale varies across the map.

Rules: G9 projection, G10 colour bar/CPT (incl. end triangles), G11 legend
content, G12 scale bar,
G13 coordinate annotations (plan asks for them but the PDF shows none, or a
``frame`` item such as ``["f", "WSne"]`` silently disables them).
"""
import argparse
import datetime as _dt
import hashlib
import json
import math
import pathlib
import re
import shlex
import subprocess
import sys


COMMAND_RE = re.compile(r"GMT_Call_Command string:\s*(gmt\s+.+)$")
MODULE_RE = re.compile(r"^([A-Za-z0-9_]+) \[(WARNING|ERROR|DEBUG)\]")
MAP_MODULES = {"basemap", "coast", "grdimage", "grdview", "plot", "plot3d",
               "text"}
CPT_MODULES = {"grdimage", "grdview", "plot", "plot3d", "colorbar"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    return json.loads(pathlib.Path(path).read_text())


def _g(value):
    return f"{float(value):g}"


def _region_parts(value):
    """Return (numeric_tuple, modifier_suffix) for a plan/GMT region value."""
    if isinstance(value, (list, tuple)):
        text = "/".join(_g(v) for v in value)
    elif isinstance(value, str):
        text = value.strip()
        if text.startswith("-R"):
            text = text[2:]
    else:
        return None, ""
    match = re.search(r"(\+[^/]*)$", text)
    suffix = match.group(1) if match else ""
    if suffix:
        text = text[: -len(suffix)]
    try:
        nums = tuple(float(v) for v in re.split(r"[/,]", text) if v != "")
    except (TypeError, ValueError):
        return None, suffix
    return nums, suffix


def _same_region(a, b, ignore_suffix=False):
    pa, sa = _region_parts(a)
    pb, sb = _region_parts(b)
    if pa is None or pb is None or len(pa) != len(pb):
        return False
    if not ignore_suffix and sa != sb:
        return False
    return all(abs(x - y) <= 1e-6 for x, y in zip(pa, pb))


def _projection(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[2:] if value.startswith("-J") else value


def _same_projection(a, b):
    return (_projection(a) or "").casefold() == (_projection(b) or "").casefold()


def _projection_family(value):
    value = (_projection(value) or "").strip()
    if not value:
        return ""
    if value[0] in "Oo" and len(value) > 1:
        return value[:2].casefold()
    return value[0].casefold()


def _options(tokens):
    result = {}
    for token in tokens:
        if len(token) > 2 and token.startswith("-") and token[1].isalpha():
            result.setdefault(token[1].upper(), []).append(token[2:])
    return result


def parse_commands(text, manifest=None):
    """Parse debug commands and attribute them to manifest steps.

    GMT emits the step PDF in ``psconvert``.  Commands between two step
    ``psconvert`` lines are exactly the commands added by the later step.
    """
    commands = []
    for lineno, line in enumerate(text.splitlines(), 1):
        match = COMMAND_RE.search(line)
        if not match:
            continue
        raw = match.group(1).strip()
        try:
            tokens = shlex.split(raw)
        except ValueError:
            tokens = raw.split()
        module = tokens[1] if len(tokens) > 1 else ""
        if module in {"figure", "end"}:
            continue
        context_match = MODULE_RE.match(line)
        commands.append({
            "line": lineno,
            "module": module,
            "context": context_match.group(1) if context_match else "",
            "command": raw,
            "tokens": tokens,
            "options": _options(tokens),
            "step": None,
        })

    stems = {}
    for step in (manifest or {}).get("steps") or []:
        if isinstance(step, dict) and step.get("id") and step.get("file"):
            stems[pathlib.Path(str(step["file"])).stem] = str(step["id"])
    pending = []
    for command in commands:
        if command["module"] == "psconvert":
            values = command["options"].get("F") or []
            if values:
                stem = pathlib.Path(values[-1]).stem
                step_id = stems.get(stem)
                if step_id:
                    for previous in pending:
                        previous["step"] = step_id
                    pending = []
            continue
        pending.append(command)
    return commands


def _walk_layers(container):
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


def _file_names(layer):
    names = set()
    for key in ("grid", "data", "table"):
        value = layer.get(key)
        if isinstance(value, str) and value.strip():
            names.add(pathlib.Path(value.strip()).name)
    return names


def _command_contains(command, name):
    if not name:
        return False
    pattern = r"(?<![A-Za-z0-9_.-])" + re.escape(name) + r"(?![A-Za-z0-9_.-])"
    return re.search(pattern, command) is not None


def _reduced_mode(plan):
    map_plan = plan.get("map") or {}
    projection = str(map_plan.get("projection") or "")
    if map_plan.get("oblique") or projection.startswith(("Oa", "OA", "Ob", "OB",
                                                        "Oc", "OC")):
        return "oblique"
    if map_plan.get("perspective") or any(
            layer.get("type") in {"grdview", "plot3d"}
            for layer in _walk_layers(plan)):
        return "3d"
    return None


def _contexts(plan):
    map_plan = plan.get("map") or {}
    frame = map_plan.get("frame_cm")
    map_region = map_plan.get("region")
    map_projection = map_plan.get("projection")
    contexts = [{"id": "map", "region": map_region,
                 "projection": map_projection, "files": set(), "kind": "map"}]

    def add_layers(layers, inherited_region, inherited_projection):
        for layer in layers or []:
            if not isinstance(layer, dict):
                continue
            region = layer.get("region") or inherited_region
            projection = layer.get("projection") or inherited_projection
            contexts.append({
                "id": str(layer.get("id") or "layer"),
                "region": region, "projection": projection,
                "files": _file_names(layer), "kind": "layer",
            })
            if layer.get("type") == "subplot":
                add_layers([panel.get("layer") for panel in layer.get("panels") or []
                            if isinstance(panel, dict)], region, projection)

    add_layers(plan.get("layers"), map_region, map_projection)
    for element in plan.get("elements") or []:
        if not (isinstance(element, dict) and element.get("type") == "inset"):
            continue
        region = element.get("region") or map_region
        projection = element.get("projection") or map_projection
        files = set()
        for layer in _walk_layers(element):
            files.update(_file_names(layer))
        contexts.append({
            "id": str(element.get("id") or "inset"), "region": region,
            "projection": projection, "files": files, "kind": "inset",
        })
        add_layers(element.get("layers"), region, projection)
    if (isinstance(frame, (list, tuple)) and len(frame) == 2
            and all(isinstance(v, (int, float)) and v > 0 for v in frame)):
        fw, fh = float(frame[0]), float(frame[1])
        contexts.append({
            "id": "page-coordinates",
            "region": [0, fw, 0, fh],
            "projection": f"X{fw:g}c/{fh:g}c",
            "files": set(),
            "kind": "page",
        })
        panels = (plan.get("layout") or {}).get("panels") or {}
        if isinstance(panels, dict):
            rows, cols = panels.get("rows"), panels.get("cols")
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
                contexts.append({
                    "id": "layout-page",
                    "region": [0, total_w, 0, total_h],
                    "projection": f"X{total_w:g}c/{total_h:g}c",
                    "files": set(), "kind": "page",
                })
    return contexts


def _candidate_contexts(command, contexts):
    step_contexts = [ctx for ctx in contexts
                     if ctx["kind"] in {"inset", "layer"}
                     and ctx["id"] == str(command.get("step"))]
    if step_contexts:
        return step_contexts
    matches = [ctx for ctx in contexts
               if ctx.get("files") and any(_command_contains(command["command"], name)
                                           for name in ctx["files"])]
    if matches:
        return matches
    if command["module"] == "text":
        return [ctx for ctx in contexts if ctx["kind"] in {"map", "page"}]
    return [ctx for ctx in contexts if ctx["kind"] == "map"]


def _oblique_region_matches(actual, planned):
    numbers, suffix = _region_parts(planned)
    if numbers is None or len(numbers) < 4:
        return False
    if "r" not in suffix:
        # Plan stores the usual west/east/south/north; GMT's oblique -R uses
        # west/south/east/north when +r is present.
        numbers = (numbers[0], numbers[2], numbers[1], numbers[3])
    actual_numbers, _ = _region_parts(actual)
    return (actual_numbers is not None and len(actual_numbers) == len(numbers)
            and all(abs(a - b) <= 1e-6 for a, b in zip(actual_numbers, numbers)))


def _map_command(command):
    if command["module"] not in MAP_MODULES:
        return False
    if command.get("context") == "legend":
        return False
    options = command.get("options") or {}
    if command["module"] == "basemap" and ("L" in options or "T" in options):
        return False
    return bool(options.get("R") or options.get("J"))


def _probe_projection(region, projection, frame_cm):
    region_text = "/".join(_g(v) for v in region)
    projection_text = _projection(projection)
    commands = []
    observed = {}
    for key in ("w", "h"):
        command = ["gmt", "mapproject", "-R" + region_text,
                   "-J" + projection_text, "-W" + key]
        commands.append(command)
        try:
            proc = subprocess.run(command, capture_output=True, text=True,
                                  timeout=20)
        except (OSError, subprocess.SubprocessError) as exc:
            return {"status": "unverified", "reason": str(exc),
                    "commands": commands, "region": region_text,
                    "projection": projection_text}
        if proc.returncode:
            return {"status": "unverified",
                    "reason": (proc.stderr or proc.stdout).strip()[-500:],
                    "commands": commands, "region": region_text,
                    "projection": projection_text}
        try:
            observed[key] = float(proc.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            return {"status": "unverified", "reason": "unparseable mapproject output",
                    "commands": commands, "region": region_text,
                    "projection": projection_text,
                    "stdout": proc.stdout.strip()}
    expected = {"w": float(frame_cm[0]), "h": float(frame_cm[1])}
    diffs = {key: observed[key] - expected[key] for key in ("w", "h")}
    rel = {key: abs(diffs[key]) / max(expected[key], 1e-9) for key in ("w", "h")}
    # Width is normally fixed directly by an uppercase projection; height is
    # derived from the region and is often rounded in plan.json.  A 5% relative
    # or 0.3 cm absolute tolerance covers that rounding without accepting a
    # different projection family.
    within = all(abs(diffs[key]) <= max(0.30, 0.05 * expected[key])
                 for key in ("w", "h"))
    severe = any(rel[key] > 0.15 for key in ("w", "h"))
    status = "PASS" if within else ("FAIL" if severe else "WARN")
    return {"status": status, "observed_cm": observed,
            "expected_cm": expected, "delta_cm": diffs,
            "relative": rel, "region": region_text,
            "projection": projection_text, "commands": commands}


def audit_projection(plan, commands):
    defects = []
    items = []
    coverage = []
    reduced = _reduced_mode(plan)
    contexts = _contexts(plan)
    checked = 0
    reduced_seen = 0
    for command in commands:
        if not _map_command(command):
            continue
        regions = command["options"].get("R") or []
        projections = command["options"].get("J") or []
        if not regions or not projections:
            continue
        if reduced:
            native_oblique = any(_projection_family(projection)[:1] == "o"
                                 for projection in projections)
            if reduced == "oblique" and native_oblique:
                reduced_seen += 1
                for region in regions:
                    ok_region = _oblique_region_matches(
                        region, (plan.get("map") or {}).get("region"))
                    if not ok_region:
                        defects.append({
                            "severity": "FAIL", "rule": "G9",
                            "element": command.get("step"),
                            "message": "斜轴实际 -R 数值与 plan.region 不一致",
                            "expected": (plan.get("map") or {}).get("region"),
                            "observed": region, "step": command.get("step"),
                            "line": command["line"],
                        })
                expected_family = _projection_family(
                    (plan.get("map") or {}).get("projection"))
                for projection in projections:
                    if _projection_family(projection) != expected_family:
                        defects.append({
                            "severity": "FAIL", "rule": "G9",
                            "element": command.get("step"),
                            "message": "斜轴实际投影族与 plan.projection 不一致",
                            "expected": expected_family,
                            "observed": projection, "step": command.get("step"),
                            "line": command["line"],
                        })
            continue

        candidates = _candidate_contexts(command, contexts)
        matched = any(
            all(_same_region(region, ctx.get("region")) for region in regions)
            and all(_same_projection(projection, ctx.get("projection"))
                    for projection in projections)
            for ctx in candidates
        )
        if matched:
            checked += 1
            items.append({
                "step": command.get("step"), "module": command["module"],
                "line": command["line"], "status": "PASS",
                "contexts": [ctx["id"] for ctx in candidates],
                "region": regions, "projection": projections,
            })
            continue
        defects.append({
            "severity": "FAIL", "rule": "G9",
            "element": command.get("step"),
            "message": (f"实际 {command['module']} 的 -R/-J 未能绑定到对应图层/"
                        "主图/页面坐标"),
            "expected": [{"id": ctx["id"], "region": ctx.get("region"),
                          "projection": ctx.get("projection")}
                         for ctx in candidates],
            "observed": {"region": regions, "projection": projections},
            "step": command.get("step"), "line": command["line"],
        })

    probe = None
    map_plan = plan.get("map") or {}
    frame = map_plan.get("frame_cm")
    region = map_plan.get("region")
    projection = map_plan.get("projection")
    region_parts, suffix = _region_parts(region)
    if reduced == "3d":
        coverage.append({
            "kind": "PROJECTION", "status": "visual_only",
            "requires_visual": "all_visual",
            "reason": "3D perspective: command geometry and probe skipped",
        })
    elif reduced == "oblique":
        coverage.append({
            "kind": "PROJECTION", "status": "visual_only",
            "requires_visual": "all_visual",
            "reason": ("oblique native/resample: region and projection family "
                       "checked from commands; frame shape needs visual review"),
        })
    elif (region_parts is not None and len(region_parts) == 4
          and isinstance(projection, str)
          and isinstance(frame, (list, tuple)) and len(frame) == 2):
        probe = _probe_projection(region, projection, frame)
        status = probe["status"]
        if status == "FAIL":
            defects.append({
                "severity": "FAIL", "rule": "G9", "element": "map",
                "message": "独立 mapproject 宽高与 plan.frame_cm 明显不符",
                "expected": probe["expected_cm"],
                "observed": probe["observed_cm"],
            })
        elif status == "WARN":
            defects.append({
                "severity": "WARN", "rule": "G9", "element": "map",
                "message": "独立 mapproject 宽高与 plan.frame_cm 有偏差",
                "expected": probe["expected_cm"],
                "observed": probe["observed_cm"],
            })
        coverage.append({
            "kind": "PROJECTION", "status": ("checked" if status == "PASS"
                                               else "unverified"),
            "probe": probe,
            **({"reason": probe.get("reason")}
               if probe.get("reason") else {}),
        })
    else:
        coverage.append({
            "kind": "PROJECTION", "status": "unverified",
            "reason": "region/projection/frame_cm insufficient for independent probe",
        })
    if not commands and probe is None:
        coverage = [entry for entry in coverage if entry.get("kind") != "PROJECTION"]
        coverage.append({"kind": "PROJECTION", "status": "unverified",
                         "reason": "render.log missing or has no GMT commands"})
    elif not commands:
        for entry in coverage:
            if entry.get("kind") == "PROJECTION":
                entry["command_evidence"] = "missing"
    items.append({"step": "probe", "module": "mapproject", "status":
                  (probe or {}).get("status", "unverified"), "probe": probe,
                  "checked_commands": checked, "reduced_commands": reduced_seen})
    return items, defects, coverage


def parse_cpt(path):
    intervals = []
    try:
        lines = pathlib.Path(path).read_text(errors="replace").splitlines()
    except OSError as exc:
        return {"status": "unverified", "reason": str(exc)}
    for line in lines:
        line = line.strip()
        if not line or line.startswith(("#", ">", "B ", "F ", "N ")):
            continue
        tokens = line.split()
        if len(tokens) < 4:
            continue
        try:
            z0, z1 = float(tokens[0]), float(tokens[2])
        except (TypeError, ValueError):
            continue
        intervals.append((z0, z1))
    if not intervals:
        return {"status": "unverified", "reason": "no numeric CPT intervals"}
    return {
        "status": "checked", "start": intervals[0][0], "end": intervals[-1][1],
        "intervals": len(intervals), "segments": intervals,
    }


TRIANGLE_MODES = {False: None, None: None, True: "both", "both": "both",
                  "b": "b", "f": "f"}


def _d_triangles(d_value):
    """Which ends of a ``-D`` string draw under/over triangles, if any."""
    if not d_value:
        return None
    found = set()
    for match in re.finditer(r"\+e([bf]?)", str(d_value)):
        found.add(match.group(1))
    if not found:
        return None
    if "" in found or found == {"b", "f"}:
        return "both"
    return "b" if "b" in found else "f"


def _expected_cpt_name(spec, element_id):
    if isinstance(spec, dict):
        return f"{element_id}.cpt"
    if isinstance(spec, str) and not any(ch.isspace() for ch in spec):
        return pathlib.Path(spec).name
    return None


def _resolve(path_text, base):
    path = pathlib.Path(str(path_text))
    return path if path.is_absolute() else (base / path)


def _series_text(series):
    try:
        return "/".join(_g(v) for v in series)
    except TypeError:
        return str(series)


def _find_makecpt(commands, cpt_path):
    basename = pathlib.Path(cpt_path).name
    found = []
    for command in commands:
        if command["module"] != "makecpt":
            continue
        if basename in command["command"] or pathlib.Path(cpt_path).stem in command["command"]:
            found.append(command)
    return found[-1] if found else None


def _numeric_pair(value):
    text = str(value).strip().replace(" ", "")
    numbers = re.findall(r"[-+]?\d+(?:\.\d+)?", text)
    return [float(v) for v in numbers]


def _same_number(a, b, tol=1e-6):
    return abs(float(a) - float(b)) <= tol


def audit_colorbars(plan, commands, plan_path, manifest_path):
    defects, items, coverage = [], [], []
    build = pathlib.Path(manifest_path).resolve().parent
    cpt_dir = build / "cpt"
    elements = [el for el in plan.get("elements") or []
                if isinstance(el, dict) and el.get("on", True)
                and el.get("type") == "colorbar"]
    if not elements:
        return items, defects, [{"kind": "CPT_COLORBAR", "status": "not_applicable",
                                 "reason": "plan has no colour bar element"}]

    layers = list(_walk_layers(plan))
    checked = 0
    for element in elements:
        element_id = str(element.get("id") or "colorbar")
        step = element_id
        step_commands = [command for command in commands if command.get("step") == step]
        colorbars = [command for command in step_commands
                     if command["module"] == "colorbar"]
        item = {"element": element_id, "step": step, "status": "unverified"}
        if not colorbars:
            item["reason"] = "no colorbar command attributed to this step"
            items.append(item)
            continue
        command = colorbars[-1]
        item.update(line=command["line"], command=command["command"])
        c_values = command["options"].get("C") or []
        expected_name = _expected_cpt_name(element.get("cpt"), element_id)
        if not c_values:
            defects.append({
                "severity": "FAIL", "rule": "G10", "element": element_id,
                "message": "colorbar 命令没有 -C，无法证明色标绑定到计划 CPT",
                "expected": expected_name, "observed": None,
                "step": step, "line": command["line"],
            })
            items.append(item)
            continue
        actual_c = c_values[-1]
        actual_name = pathlib.Path(actual_c).name
        item["expected_cpt"] = expected_name
        item["actual_cpt"] = actual_c
        if expected_name and actual_name != expected_name:
            defects.append({
                "severity": "FAIL", "rule": "G10", "element": element_id,
                "message": "colorbar 的 -C 不是该元素计划 CPT",
                "expected": expected_name, "observed": actual_name,
                "step": step, "line": command["line"],
            })
        cpt_path = _resolve(actual_c, build)
        cpt_data = None
        if cpt_path.exists():
            cpt_data = parse_cpt(cpt_path)
            item["cpt"] = cpt_data
            spec = element.get("cpt")
            if isinstance(spec, dict) and cpt_data.get("status") == "checked":
                series = spec.get("range")
                if isinstance(series, (list, tuple)) and len(series) >= 2:
                    if not (_same_number(cpt_data["start"], series[0], 1e-4)
                            and _same_number(cpt_data["end"], series[1], 1e-4)):
                        defects.append({
                            "severity": "FAIL", "rule": "G10",
                            "element": element_id,
                            "message": "生成 CPT 的数值范围与 plan.cpt.range 不一致",
                            "expected": [series[0], series[1]],
                            "observed": [cpt_data["start"], cpt_data["end"]],
                            "step": step,
                        })
                    if len(series) >= 3 and float(series[2]) != 0:
                        expected_n = round((float(series[1]) - float(series[0]))
                                           / float(series[2]))
                        if abs(cpt_data["intervals"] - expected_n) > 1:
                            defects.append({
                                "severity": "FAIL", "rule": "G10",
                                "element": element_id,
                                "message": "生成 CPT 的分段数与 plan.cpt.range 步长不符",
                                "expected": expected_n,
                                "observed": cpt_data["intervals"],
                                "step": step,
                            })
                makecpt = _find_makecpt(step_commands, actual_c)
                if makecpt:
                    item["makecpt"] = makecpt["command"]
                    base = spec.get("base")
                    actual_base = (makecpt["options"].get("C") or [None])[-1]
                    if base and actual_base != base:
                        defects.append({
                            "severity": "FAIL", "rule": "G10",
                            "element": element_id,
                            "message": "makecpt 的基表与 plan.cpt.base 不一致",
                            "expected": base, "observed": actual_base,
                            "step": step, "line": makecpt["line"],
                        })
                    actual_t = (makecpt["options"].get("T") or [None])[-1]
                    expected_t = _series_text(series) if series else None
                    actual_t_text = (str(actual_t).replace(",", "/")
                                     if actual_t is not None else None)
                    if (actual_t_text and expected_t
                            and actual_t_text != expected_t):
                        defects.append({
                            "severity": "FAIL", "rule": "G10",
                            "element": element_id,
                            "message": "makecpt 的 -T 与 plan.cpt.range 不一致",
                            "expected": expected_t, "observed": actual_t,
                            "step": step, "line": makecpt["line"],
                        })
                    reverse = bool(spec.get("reverse", False))
                    if ("I" in makecpt["options"]) != reverse:
                        defects.append({
                            "severity": "FAIL", "rule": "G10",
                            "element": element_id,
                            "message": "makecpt 反向选项与 plan.cpt.reverse 不一致",
                            "expected": reverse, "observed": "I" in makecpt["options"],
                            "step": step, "line": makecpt["line"],
                        })
                # A colour bar for a data layer must not silently use a
                # different CPT when both plan specs are identical.
                for layer in layers:
                    if layer.get("cmap") != spec or not layer.get("id"):
                        continue
                    layer_cpt = cpt_dir / f"{layer['id']}.cpt"
                    if layer_cpt.exists() and cpt_path.exists():
                        if sha256(layer_cpt) != sha256(cpt_path):
                            defects.append({
                                "severity": "FAIL", "rule": "G10",
                                "element": element_id,
                                "message": ("色标 CPT 与同 spec 数据图层 CPT 内容不同；"
                                            "可能把色标绑到了别的图层"),
                                "expected": str(layer_cpt.relative_to(build)),
                                "observed": str(cpt_path.relative_to(build)),
                                "step": step,
                            })
        elif isinstance(element.get("cpt"), dict):
            defects.append({
                "severity": "FAIL", "rule": "G10", "element": element_id,
                "message": "colorbar 指向的 CPT 文件不存在",
                "expected": expected_name, "observed": str(cpt_path),
                "step": step,
            })

        label = element.get("label")
        if not label:
            frames = element.get("frame")
            values = [frames] if isinstance(frames, str) else (frames or [])
            for value in values:
                match = re.search(r"\+l(.+)$", str(value))
                if match:
                    label = match.group(1)
                    break
        if label:
            normalized = re.sub(r"\s+", " ", command["command"])
            if str(label).casefold() not in normalized.casefold():
                defects.append({
                    "severity": "FAIL", "rule": "G10", "element": element_id,
                    "message": "colorbar 实际命令缺少计划标签",
                    "expected": label, "observed": command["command"],
                    "step": step, "line": command["line"],
                })

        d_value = (command["options"].get("D") or [None])[-1]
        expected_tri = TRIANGLE_MODES.get(element.get("triangles", False),
                                          "invalid")
        observed_tri = _d_triangles(d_value)
        item["triangles"] = {"expected": expected_tri,
                             "observed": observed_tri}
        if expected_tri == "invalid":
            defects.append({
                "severity": "FAIL", "rule": "G10", "element": element_id,
                "message": "colorbar.triangles 取值非法",
                "expected": "false|true|'b'|'f'",
                "observed": element.get("triangles"),
                "step": step, "line": command["line"],
            })
        elif expected_tri and observed_tri is None:
            defects.append({
                "severity": "FAIL", "rule": "G10", "element": element_id,
                "message": "色标缺少计划要求的端点三角（-D 缺 +e）",
                "expected": expected_tri, "observed": None,
                "step": step, "line": command["line"],
            })
        elif expected_tri and observed_tri != expected_tri:
            defects.append({
                "severity": "WARN", "rule": "G10", "element": element_id,
                "message": "色标端点三角与计划不一致",
                "expected": expected_tri, "observed": observed_tri,
                "step": step, "line": command["line"],
            })
        elif not expected_tri and observed_tri:
            defects.append({
                "severity": "WARN", "rule": "G10", "element": element_id,
                "message": "计划未声明 triangles，但命令画了端点三角",
                "expected": None, "observed": observed_tri,
                "step": step, "line": command["line"],
            })
        size = element.get("size_cm")
        if d_value and isinstance(size, (list, tuple)) and len(size) >= 2:
            match = re.search(r"\+w([^+]+)", d_value)
            if match:
                pair = _numeric_pair(match.group(1))
                horizontal = "+h" in d_value
                expected_pair = ([float(size[0]), float(size[1])] if horizontal
                                 else [float(size[1]), float(size[0])])
                if len(pair) >= 2 and not all(
                        _same_number(a, b, 0.02)
                        for a, b in zip(pair[:2], expected_pair)):
                    defects.append({
                        "severity": "FAIL", "rule": "G10",
                        "element": element_id,
                        "message": "colorbar 的 -D+w 长度/厚度与 plan.size_cm 不一致",
                        "expected": expected_pair, "observed": pair[:2],
                        "step": step, "line": command["line"],
                    })
        item["status"] = ("FAIL" if any(d.get("rule") == "G10"
                                        and d.get("severity") == "FAIL"
                                        and d.get("element") == element_id
                                        for d in defects) else "PASS")
        if item["status"] == "PASS":
            checked += 1
        items.append(item)

    if checked == len(elements):
        coverage.append({"kind": "CPT_COLORBAR", "status": "checked",
                         "elements": len(elements)})
    else:
        coverage.append({"kind": "CPT_COLORBAR", "status": "unverified",
                         "checked": checked, "elements": len(elements),
                         "reason": "one or more colour bars lack command/CPT evidence"})
    return items, defects, coverage


def _pdf_text_spans(path):
    try:
        import pymupdf  # type: ignore
        page = pymupdf.open(str(path))[0]
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)
    spans = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = re.sub(r"\s+", " ", str(span.get("text") or "")).strip()
                if text:
                    spans.append({"text": text, "bbox": tuple(span["bbox"])})
    return spans, None


def _new_text_spans(current, previous, tolerance=3.0):
    """Current spans minus matching spans in the previous cumulative PDF.

    PDF rendering can move an unchanged label by ~0.1 pt between snapshots, so
    exact bbox equality would make every old tick label look new.  Match on
    identical text and a nearby bbox, consuming repeated labels by count.
    """
    remaining = list(previous or [])
    new = []
    for span in current or []:
        found = None
        for index, old in enumerate(remaining):
            if old["text"] != span["text"]:
                continue
            if all(abs(a - b) <= tolerance
                   for a, b in zip(old["bbox"], span["bbox"])):
                found = index
                break
        if found is None:
            new.append(span)
        else:
            remaining.pop(found)
    return new


AXIS_NEEDLES = (
    "标注经纬度", "经纬度标注", "经纬度注记", "注记经纬度", "标经纬度",
    "经度注记", "纬度注记", "坐标注记", "轴注记", "刻度标注",
    "annotated axes", "axis annotation", "axis label", "tick label",
    "lon/lat label", "coordinate label",
)
AXIS_LABEL_RE = re.compile(
    r"^[−-]?\d+(?:\.\d+)?(?:°[^A-Za-z]*)?[NSEW]?$"   # 137°30'E, 30°N, 0°
    r"|^[−-]?\d+(?:\.\d+)?$"                        # projected/meters/depth
)
FRAME_FLAG_RE = re.compile(r"^[WESNwesnafg]+$")
ANNOTATION_ITEM_RE = re.compile(r"^[XYZxyz]?a")     # -B item "af", "xa60f30"


def _axis_requirement(plan):
    """Plan prose that explicitly asks for coordinate annotations.

    Kept to affirmative phrasings: a bare "经纬度" also appears in requirement
    text that asks for ticks *without* labels, so it is not a needle.
    """
    texts = []
    for item in plan.get("acceptance") or []:
        if isinstance(item, dict):
            for key in ("description", "text", "requirement"):
                if item.get(key):
                    texts.append(str(item[key]))
    for key in ("note", "notes", "description", "title"):
        if plan.get(key):
            texts.append(str(plan[key]))
    matched = []
    for text in texts:
        lowered = text.casefold()
        if any(needle in lowered for needle in AXIS_NEEDLES) and text not in matched:
            matched.append(text)
    map_plan = plan.get("map") if isinstance(plan.get("map"), dict) else {}
    frame = map_plan.get("frame")
    for value in ([frame] if isinstance(frame, str) else (frame or [])):
        if any(ANNOTATION_ITEM_RE.match(part)
               for part in re.split(r"\+", str(value))):
            snippet = f"map.frame={value}"
            if snippet not in matched:
                matched.append(snippet)
    return matched


def _frame_flag_items(commands):
    """Bare ``-B`` frame items such as ``f`` or ``WSne`` (not ``xa6f3``)."""
    items = []
    for command in commands:
        for value in command["options"].get("B") or []:
            for part in re.split(r"\+", str(value)):
                if part and FRAME_FLAG_RE.match(part):
                    items.append((command, part))
    return items


def _command_annotation_items(commands):
    """``-B`` items that ask GMT for annotations, e.g. ``af`` or ``xa60f30``."""
    items = []
    for command in commands:
        for value in command["options"].get("B") or []:
            for part in re.split(r"\+", str(value)):
                if part and ANNOTATION_ITEM_RE.match(part):
                    items.append((command, part))
    return items


def _coordinate_labels(spans):
    return [span["text"] for span in spans
            if AXIS_LABEL_RE.match(span["text"].replace(" ", ""))]


def audit_axes(plan, commands, manifest_path):
    """G13: annotations the plan or the commands ask for must reach the PDF."""
    required = _axis_requirement(plan)
    annotating = _command_annotation_items(commands)
    if not required and not annotating:
        return [], [], [{"kind": "AXIS_ANNOTATION", "status": "not_applicable",
                         "reason": "plan and commands do not ask for annotations"}]

    defects, items = [], []
    manifest = load_json(manifest_path) if pathlib.Path(manifest_path).exists() else {}
    final = manifest.get("final")
    spans, error = (None, "manifest has no final PDF") if not final \
        else _pdf_text_spans(final)
    labels = _coordinate_labels(spans) if spans else []
    muted = [(command, part) for command, part in _frame_flag_items(commands)
             if "f" in part and "a" not in part]

    item = {"element": "axes", "status": "unverified",
            "requirement": (required[0][:160] if required
                            else next((c["command"] for c, _ in annotating), "")),
            "coordinate_labels": len(labels), "sample": labels[:6]}
    if len(labels) >= 2:
        item["status"] = "PASS"
    elif muted:
        command, part = muted[0]
        item["reason"] = f"frame 项 '{part}' 含 'f' 但无 'a'，关闭了全部注记"
        defects.append({
            "severity": "FAIL", "rule": "G13", "element": "axes",
            "message": f"frame 项 '{part}' 含 'f' 标志且无 'a'，会关闭全部坐标注记"
                       f"（GMT 6.7 实测）；要注记须写 'af'",
            "expected": "af", "observed": part,
            "step": command.get("step"), "line": command["line"],
        })
    elif spans is None:
        item["reason"] = f"cannot read final PDF: {error}"
    else:
        item["reason"] = "最终 PDF 文本层没有任何坐标标签"
        defects.append({
            "severity": "FAIL", "rule": "G13", "element": "axes",
            "message": "计划/命令要求坐标注记，但最终 PDF 里一处坐标标签也没有",
            "expected": (required[0][:120] if required
                         else annotating[0][1]),
            "observed": len(labels),
            "step": annotating[0][0].get("step") if annotating else None,
        })
    items.append(item)
    status = "checked" if item["status"] == "PASS" else "unverified"
    coverage = [{"kind": "AXIS_ANNOTATION", "status": status,
                 "coordinate_labels": len(labels)}]
    return items, defects, coverage


def compare_legend_texts(expected, observed):
    """Compare ordered legend labels.  Empty extraction is unverified, not PASS."""
    expected = [re.sub(r"\s+", " ", str(v)).strip() for v in expected]
    observed = [re.sub(r"\s+", " ", str(v)).strip() for v in observed]
    if not expected:
        return {"status": "not_applicable", "expected": expected,
                "observed": observed}
    if not observed:
        return {"status": "unverified", "reason": "PDF text extraction returned no legend text",
                "expected": expected, "observed": observed}
    # A legend header (GMT spec ``H`` line) is not one of plan.items[].text.
    # Allow exactly one leading header when every expected item follows in
    # order; a missing/extra item anywhere else still fails.
    title = None
    if (len(observed) == len(expected) + 1
            and observed[0] not in expected
            and observed[1:] == expected):
        title = observed[0]
        observed = observed[1:]
    if observed == expected:
        return {"status": "PASS", "expected": expected, "observed": observed,
                **({"title": title} if title else {})}
    missing = [value for value in expected if value not in observed]
    extra = [value for value in observed if value not in expected]
    if missing:
        status = "FAIL"
    elif extra:
        status = "FAIL"
    else:
        status = "FAIL"
    return {"status": status, "expected": expected, "observed": observed,
            "missing": missing, "extra": extra,
            "reason": "legend text differs in presence or order"}


def audit_legends(plan, commands, manifest_path):
    defects, items, coverage = [], [], []
    elements = [el for el in plan.get("elements") or []
                if isinstance(el, dict) and el.get("on", True)
                and el.get("type") == "legend"]
    if not elements:
        return items, defects, [{"kind": "LEGEND_CONTENT", "status": "not_applicable",
                                 "reason": "plan has no legend element"}]
    manifest = load_json(manifest_path) if pathlib.Path(manifest_path).exists() else {}
    steps = [step for step in manifest.get("steps") or [] if isinstance(step, dict)]
    steps_by_id = {str(step.get("id")): index for index, step in enumerate(steps)}
    steps_dir = pathlib.Path(manifest_path).resolve().parent / "steps"
    checked = 0
    for element in elements:
        element_id = str(element.get("id") or "legend")
        item = {"element": element_id, "status": "unverified"}
        step_commands = [command for command in commands if command.get("step") == element_id]
        legend_commands = [command for command in step_commands
                           if command["module"] == "legend"]
        if not legend_commands:
            item["reason"] = "no legend command attributed to this step"
            items.append(item)
            continue
        command = legend_commands[-1]
        item.update(line=command["line"], command=command["command"])
        d_value = (command["options"].get("D") or [None])[-1]
        size = element.get("size_cm")
        if d_value and isinstance(size, (list, tuple)) and size:
            match = re.search(r"\+w([^+]+)", d_value)
            if match:
                width = _numeric_pair(match.group(1))
                if width and not _same_number(width[0], float(size[0]), 0.02):
                    defects.append({
                        "severity": "FAIL", "rule": "G11", "element": element_id,
                        "message": "legend 的 -D+w 宽度与 plan.size_cm[0] 不一致",
                        "expected": float(size[0]), "observed": width[0],
                        "step": element_id, "line": command["line"],
                    })
            anchor = element.get("anchor")
            match_j = re.search(r"\+j([A-Za-z]{2})", d_value)
            if anchor and match_j and match_j.group(1).upper() != str(anchor).upper():
                defects.append({
                    "severity": "FAIL", "rule": "G11", "element": element_id,
                    "message": "legend 的锚点与 plan.anchor 不一致",
                    "expected": anchor, "observed": match_j.group(1),
                    "step": element_id, "line": command["line"],
                })

        idx = steps_by_id.get(element_id)
        if idx is None:
            item["reason"] = "legend step missing from manifest"
            items.append(item)
            continue
        current = steps_dir / str(steps[idx].get("file"))
        previous = (steps_dir / str(steps[idx - 1].get("file"))
                    if idx > 0 else None)
        current_spans, error = _pdf_text_spans(current)
        if current_spans is None:
            item["reason"] = f"cannot read legend step PDF: {error}"
            items.append(item)
            continue
        previous_spans = []
        if previous and previous.exists():
            previous_spans, _ = _pdf_text_spans(previous)
            previous_spans = previous_spans or []
        new_spans = _new_text_spans(current_spans, previous_spans)
        new_spans.sort(key=lambda span: (round(span["bbox"][1], 1),
                                         round(span["bbox"][0], 1)))
        observed = [span["text"] for span in new_spans]
        expected = [str(item.get("text") or "") for item in element.get("items") or []
                    if isinstance(item, dict) and item.get("text")]
        comparison = compare_legend_texts(expected, observed)
        item["text_check"] = comparison
        item["status"] = comparison["status"]
        if comparison["status"] == "FAIL":
            defects.append({
                "severity": "FAIL", "rule": "G11", "element": element_id,
                "message": "legend 实际文字与 plan.items[].text 缺项/多项/顺序不符",
                "expected": comparison.get("expected"),
                "observed": comparison.get("observed"), "step": element_id,
            })
        elif comparison["status"] == "unverified":
            item["reason"] = comparison.get("reason")
        if item["status"] == "PASS":
            checked += 1
        items.append(item)
    if checked == len(elements):
        coverage.append({"kind": "LEGEND_CONTENT", "status": "checked",
                         "elements": len(elements)})
    else:
        coverage.append({"kind": "LEGEND_CONTENT", "status": "unverified",
                         "checked": checked, "elements": len(elements),
                         "reason": "legend text/command evidence incomplete"})
    return items, defects, coverage


def _normalize_length(value):
    text = str(value).strip().lower().replace(" ", "")
    text = text.replace("km", "k")
    if re.fullmatch(r"[-+]?\d+(?:\.\d+)?", text):
        return text
    return text


def audit_scalebars(plan, commands):
    defects, items, coverage = [], [], []
    elements = [el for el in plan.get("elements") or []
                if isinstance(el, dict) and el.get("on", True)
                and el.get("type") == "scalebar"]
    if not elements:
        return items, defects, [{"kind": "SCALEBAR", "status": "not_applicable",
                                 "reason": "plan has no scale bar element"}]
    checked = 0
    for element in elements:
        element_id = str(element.get("id") or "scalebar")
        item = {"element": element_id, "status": "unverified"}
        step_commands = [command for command in commands if command.get("step") == element_id]
        bars = [command for command in step_commands
                if command["module"] == "basemap" and "L" in command["options"]]
        if not bars:
            item["reason"] = "no basemap -L command attributed to this step"
            items.append(item)
            continue
        command = bars[-1]
        token = (command["options"].get("L") or [""])[-1]
        item.update(line=command["line"], command=command["command"], token=token)
        expected_length = element.get("length")
        if expected_length is None and element.get("length_km") is not None:
            expected_length = f"{_g(element['length_km'])}k"
        match = re.search(r"w([^+]+)", token)
        actual_length = match.group(1) if match else None
        item["expected_length"] = expected_length
        item["actual_length"] = actual_length
        if expected_length is not None and (
                actual_length is None
                or _normalize_length(actual_length) != _normalize_length(expected_length)):
            defects.append({
                "severity": "FAIL", "rule": "G12", "element": element_id,
                "message": "比例尺命令的 -L+w 长度与 plan.length/length_km 不一致",
                "expected": expected_length, "observed": actual_length,
                "step": element_id, "line": command["line"],
            })
        expected_unit = bool(element.get("unit", False))
        actual_unit = "+u" in token
        item["expected_unit"] = expected_unit
        item["actual_unit"] = actual_unit
        if expected_unit != actual_unit:
            defects.append({
                "severity": "FAIL", "rule": "G12", "element": element_id,
                "message": "比例尺命令的 +u 与 plan.unit 不一致",
                "expected": expected_unit, "observed": actual_unit,
                "step": element_id, "line": command["line"],
            })
        elif element.get("length_km") is not None and not expected_unit:
            defects.append({
                "severity": "WARN", "rule": "G12", "element": element_id,
                "message": "比例尺有 length_km 但未开启 unit；图面刻度和标注可能不带单位",
                "expected": "unit=true (+u)", "observed": "unit=false",
                "step": element_id, "line": command["line"],
            })
        anchor = element.get("anchor")
        match_j = re.search(r"j([A-Za-z]{2})", token)
        if anchor and (not match_j or match_j.group(1).upper() != str(anchor).upper()):
            defects.append({
                "severity": "FAIL", "rule": "G12", "element": element_id,
                "message": "比例尺命令的锚点与 plan.anchor 不一致",
                "expected": anchor, "observed": match_j.group(1) if match_j else None,
                "step": element_id, "line": command["line"],
            })
        offset = element.get("offset_cm")
        match_xy = re.search(
            r"x([-+]?\d+(?:\.\d+)?)/([-+]?\d+(?:\.\d+)?)", token)
        if isinstance(offset, (list, tuple)) and len(offset) >= 2 and match_xy:
            observed_xy = [float(match_xy.group(1)), float(match_xy.group(2))]
            if not all(_same_number(a, b, 0.02)
                       for a, b in zip(offset[:2], observed_xy)):
                defects.append({
                    "severity": "FAIL", "rule": "G12", "element": element_id,
                    "message": "比例尺命令的 x/y 与 plan.offset_cm 不一致",
                    "expected": list(offset[:2]), "observed": observed_xy,
                    "step": element_id, "line": command["line"],
                })
        fancy = bool(element.get("fancy", True))
        if fancy != ("+f" in token):
            defects.append({
                "severity": "FAIL", "rule": "G12", "element": element_id,
                "message": "比例尺命令的 +f 与 plan.fancy 不一致",
                "expected": fancy, "observed": "+f" in token,
                "step": element_id, "line": command["line"],
            })
        related = [d for d in defects if d.get("rule") == "G12"
                   and d.get("element") == element_id]
        item["status"] = ("FAIL" if any(d.get("severity") == "FAIL"
                                        for d in related)
                          else "WARN" if related else "PASS")
        if item["status"] in {"PASS", "WARN"}:
            checked += 1
        items.append(item)
    if checked == len(elements):
        coverage.append({"kind": "SCALEBAR", "status": "checked",
                         "elements": len(elements),
                         "policy": "command-only; no physical-km inference; "
                                   "unit/+u presence checked"})
    else:
        coverage.append({"kind": "SCALEBAR", "status": "unverified",
                         "checked": checked, "elements": len(elements),
                         "reason": "scale-bar command evidence incomplete"})
    return items, defects, coverage


def audit(log_path, plan_path, manifest_path, out_path=None):
    log_path = pathlib.Path(log_path)
    plan_path = pathlib.Path(plan_path)
    manifest_path = pathlib.Path(manifest_path)
    plan = load_json(plan_path)
    manifest = load_json(manifest_path) if manifest_path.exists() else {}
    text = log_path.read_text(errors="replace") if log_path.exists() else ""
    commands = parse_commands(text, manifest)

    projection_items, projection_defects, projection_coverage = \
        audit_projection(plan, commands)
    colorbar_items, colorbar_defects, colorbar_coverage = \
        audit_colorbars(plan, commands, plan_path, manifest_path)
    legend_items, legend_defects, legend_coverage = \
        audit_legends(plan, commands, manifest_path)
    scalebar_items, scalebar_defects, scalebar_coverage = \
        audit_scalebars(plan, commands)
    axis_items, axis_defects, axis_coverage = \
        audit_axes(plan, commands, manifest_path)
    defects = (projection_defects + colorbar_defects
               + legend_defects + scalebar_defects + axis_defects)
    coverage = (projection_coverage + colorbar_coverage
                + legend_coverage + scalebar_coverage + axis_coverage)
    result = {
        "schema_version": 1,
        "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "plan": str(plan_path),
        "plan_sha256": sha256(plan_path) if plan_path.exists() else None,
        "manifest": str(manifest_path),
        "manifest_sha256": sha256(manifest_path) if manifest_path.exists() else None,
        "render_log": str(log_path),
        "render_log_sha256": sha256(log_path) if log_path.exists() else None,
        "commands": len(commands),
        "projection": {"items": projection_items, "coverage": projection_coverage},
        "colorbars": {"items": colorbar_items, "coverage": colorbar_coverage},
        "legends": {"items": legend_items, "coverage": legend_coverage},
        "scalebars": {"items": scalebar_items, "coverage": scalebar_coverage},
        "axes": {"items": axis_items, "coverage": axis_coverage},
        "defects": defects,
        "coverage": coverage,
        "summary": {
            "fail": sum(1 for defect in defects if defect["severity"] == "FAIL"),
            "warn": sum(1 for defect in defects if defect["severity"] == "WARN"),
            "projection_commands": sum(
                int(item.get("checked_commands", 0))
                for item in projection_items if isinstance(item, dict))
            + sum(int(item.get("reduced_commands", 0))
                  for item in projection_items if isinstance(item, dict)),
            "colorbars": len(colorbar_items),
            "legends": len(legend_items),
            "scalebars": len(scalebar_items),
            "axes": len(axis_items),
        },
    }
    if out_path:
        pathlib.Path(out_path).write_text(json.dumps(
            result, ensure_ascii=False, indent=2))
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workdir", default=".")
    ap.add_argument("--plan", default="plan.json")
    ap.add_argument("--manifest", default="build/manifest.json")
    ap.add_argument("--log", default="build/render.log")
    ap.add_argument("--out", default="build/semantic_audit.json")
    args = ap.parse_args()
    wd = pathlib.Path(args.workdir).resolve()
    def at(value):
        path = pathlib.Path(value)
        return path if path.is_absolute() else wd / path
    try:
        result = audit(at(args.log), at(args.plan), at(args.manifest), at(args.out))
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    summary = result["summary"]
    print("semantic audit: {colorbars} colourbar(s), {legends} legend(s), "
          "{scalebars} scalebar(s), {axes} axis check(s), {fail} FAIL, "
          "{warn} WARN".format(**summary))
    return 1 if summary["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
