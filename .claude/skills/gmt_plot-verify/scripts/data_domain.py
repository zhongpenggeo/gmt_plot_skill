#!/usr/bin/env python3
"""Compare plan data domains with the map's display region.

    python data_domain.py --plan plan.json --out build/domain_audit.json

The geometry checker proves where the frame is; this module proves whether
data actually falls inside it.  Grids use ``gmt grdinfo -Cn -M``; tables use
``gmt select`` with the first two columns; focal mechanisms use their event
coordinates.  A result is WARN-only in the first release.  Unsupported/raw
layers are recorded as ``unverified`` rather than guessed.

Thresholds are the single source of truth here:
  grid/region overlap < 90%       WARN
  display-region NaN ratio > 20%  WARN
  table outside ratio > 10%       WARN (zero records inside also WARN)
  data z range outside CPT range  WARN (CPT saturation)
"""
import argparse
import hashlib
import json
import math
import pathlib
import re
import shutil
import subprocess
import sys


GRID_OVERLAP_MIN = 0.90
NAN_FRAC_MAX = 0.20
TABLE_OUTSIDE_MAX = 0.10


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
    if len(nums) < 4:
        return None
    return nums[:4]


def _region_text(region):
    if not region:
        return None
    return "/".join(f"{v:g}" for v in region)


def _path(value, base):
    if not isinstance(value, str) or not value.strip():
        return None
    if value.startswith(("@", "http://", "https://")):
        return value.strip()
    path = pathlib.Path(value)
    return path if path.is_absolute() else pathlib.Path(base) / path


def _remote_or_template(value):
    text = str(value).strip()
    return (text.startswith(("@", "http://", "https://", "srtm", "earth_relief"))
            or "%" in text or "$" in text)


def _first_data_line(path):
    with open(path, errors="replace") as handle:
        for line in handle:
            text = line.strip()
            if not text or text.startswith(("#", ">")):
                continue
            return text
    return None


def _table_xy_issue(path):
    """Return a human-readable issue when the first two columns are not numeric."""
    header = _has_header(str(path))
    try:
        with open(path, errors="replace") as handle:
            rows = [line.strip() for line in handle
                    if line.strip() and not line.strip().startswith(("#", ">"))]
    except OSError as exc:
        return f"无法读取表格 {path}: {exc}"
    if header:
        rows = rows[1:]
    if not rows:
        return f"表格 {path} 没有数据行"
    parts = rows[0].split()
    if len(parts) < 2:
        return f"表格 {path} 首行少于两列: {rows[0]!r}"
    try:
        float(parts[0]); float(parts[1])
    except ValueError:
        return f"表格 {path} 前两列不是数值坐标: {rows[0]!r}"
    return None


def local_preflight(plan_path):
    """Zero-GMT data gate: local paths exist and tables have numeric x/y.

    This is intentionally smaller than :func:`audit`.  It catches the common
    pre-render failure (a plan points at a file that was never downloaded)
    without requiring GMT or reading grid headers.
    """
    plan_path = pathlib.Path(plan_path).resolve()
    plan = json.loads(plan_path.read_text())
    base = plan_path.parent
    result = {"schema_version": 1, "plan_sha256": sha256(plan_path),
              "layers": [], "errors": []}
    for layer in _walk_layers(plan):
        kind = layer.get("type")
        fields = []
        if kind in {"grdimage", "grdview"}:
            fields = ["grid"] + (["drape_grid"] if kind == "grdview" else [])
        elif kind in {"plot", "categorical", "histogram"}:
            fields = ["data"]
        elif kind == "plot3d":
            fields = ["data"]
        elif kind in {"raw", "coast", "frame", "text", "subplot"}:
            continue
        for field in fields:
            lid = layer.get("id") or kind
            value = layer.get(field)
            entry = {"id": lid, "type": kind, "field": field,
                     "value": value, "status": "unverified"}
            if not isinstance(value, str) or not value.strip():
                entry["status"] = "missing-field"
                entry["message"] = f"{kind} 图层缺少 {field}"
            elif _remote_or_template(value):
                entry["status"] = "skipped-remote-or-template"
            else:
                path = pathlib.Path(value).expanduser()
                if not path.is_absolute():
                    path = base / path
                if not path.is_file():
                    entry["status"] = "missing-file"
                    entry["message"] = f"本地数据文件不存在: {path}"
                elif path.stat().st_size == 0:
                    entry["status"] = "empty-file"
                    entry["message"] = f"本地数据文件为空: {path}"
                elif kind in {"plot", "categorical", "histogram"}:
                    issue = _table_xy_issue(path)
                    if issue:
                        entry["status"] = "unreadable-table"
                        entry["message"] = issue
                    else:
                        entry["status"] = "checked"
                else:
                    entry["status"] = "checked"
            if entry["status"] in {"missing-field", "missing-file", "empty-file",
                                   "unreadable-table"}:
                result["errors"].append(entry)
            result["layers"].append(entry)
    return result


def _run(args, input_text=None):
    return subprocess.run(["gmt", *args], input=input_text, text=True,
                          capture_output=True)


def _float_or_none(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _grdinfo(path, region=None, force=False):
    if not shutil.which("gmt"):
        return None, "gmt not on PATH"
    args = ["grdinfo", "-Cn"]
    args.append("-Mf" if force else "-M")
    if region:
        args.extend(["-R" + _region_text(region)])
    args.append(str(path))
    proc = _run(args)
    if proc.returncode:
        return None, (proc.stderr or proc.stdout).strip()[-500:]
    fields = proc.stdout.split()
    if len(fields) < 12:
        return None, f"short grdinfo output: {proc.stdout!r}"
    try:
        nums = [float(v) for v in fields]
    except ValueError:
        return None, f"non-numeric grdinfo output: {fields!r}"
    return {
        "w": nums[0], "e": nums[1], "s": nums[2], "n": nums[3],
        "zmin": nums[4], "zmax": nums[5],
        "nx": int(round(nums[8])), "ny": int(round(nums[9])),
        "n_nan": int(round(nums[-3])),
        "registration": int(round(nums[-2])),
        "gtype": int(round(nums[-1])),
    }, None


def _overlap_frac(region, stats):
    if not region or not stats:
        return 0.0
    rw, re_, rs, rn = region
    aw, ae = max(rw, stats["w"]), min(re_, stats["e"])
    as_, an = max(rs, stats["s"]), min(rn, stats["n"])
    if ae <= aw or an <= as_:
        return 0.0
    region_area = max((re_ - rw) * (rn - rs), 1e-12)
    return max(0.0, min(1.0, (ae - aw) * (an - as_) / region_area))


def _has_header(path):
    if not isinstance(path, str) or path.startswith(("@", "http://", "https://")):
        return False
    p = pathlib.Path(path)
    if not p.exists() or not p.is_file():
        return False
    try:
        with p.open(errors="replace") as handle:
            for line in handle:
                text = line.strip()
                if not text or text.startswith(("#", ">")):
                    continue
                parts = text.split()
                if len(parts) < 2:
                    return False
                try:
                    float(parts[0]); float(parts[1])
                except ValueError:
                    return True
                return False
    except OSError:
        return False
    return False


def _table_count(path, region, header, reverse=False):
    args = ["select", str(path), "-R" + _region_text(region), "-i0,1"]
    if reverse:
        args.append("-Ir")
    if header:
        args.append("-h1")
    proc = _run(args)
    if proc.returncode:
        return None, (proc.stderr or proc.stdout).strip()[-500:]
    count = 0
    for line in proc.stdout.splitlines():
        text = line.strip()
        if text and not text.startswith(("#", ">")):
            count += 1
    return count, None


def _table_info(path, header):
    args = ["info", str(path), "-C", "-i0,1"]
    if header:
        args.append("-h1")
    proc = _run(args)
    if proc.returncode:
        return None, (proc.stderr or proc.stdout).strip()[-500:]
    fields = proc.stdout.split()
    if len(fields) < 4:
        return None, f"short gmt info output: {proc.stdout!r}"
    try:
        return [float(v) for v in fields[:4]], None
    except ValueError:
        return None, f"non-numeric gmt info output: {fields!r}"


def _cpt_range(spec):
    if isinstance(spec, dict):
        rng = spec.get("range")
        if isinstance(rng, (list, tuple)) and len(rng) >= 2:
            try:
                lo, hi = float(rng[0]), float(rng[1])
            except (TypeError, ValueError):
                return None
            return (lo, hi) if lo < hi else None
        return None
    if not isinstance(spec, str) or any(ch.isspace() for ch in spec.strip()):
        return None
    if not shutil.which("gmt"):
        return None
    proc = _run(["makecpt", "-C" + spec.strip(), "-H"])
    if proc.returncode:
        return None
    values = []
    for line in proc.stdout.splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        fields = text.split()
        z0 = _float_or_none(fields[0])
        if z0 is None:          # B/F/N/L/C rows carry no numeric interval
            continue
        # A colour row is ``z0 <color> z1 <color>`` where <color> is either one
        # ``r/g/b`` token or three separate tokens.  The upper edge is z1, not
        # the z0 of the next row: a discrete CPT ending ``14 c 15 c`` spans
        # 0..15, and reading only z0 made every last interval look saturated.
        # One-token colour ("r/g/b", "h-s-v", gray) keeps z1 at index 2;
        # three-token "r g b" moves it to index 4.  Eight or more fields is
        # always the three-token form (optionally plus a trailing L/U/B label).
        z1 = None
        if len(fields) >= 8:
            z1 = _float_or_none(fields[4])
        elif len(fields) >= 3:
            z1 = _float_or_none(fields[2])
            if z1 is None and len(fields) >= 5:
                z1 = _float_or_none(fields[4])
        values.extend(v for v in (z0, z1) if v is not None)
    return (min(values), max(values)) if len(values) >= 2 else None


def _add_warning(result, lid, message, expected, observed):
    result["warnings"].append({
        "layer": lid, "rule": "G8", "message": message,
        "expected": expected, "observed": observed,
    })


def _audit_grid(layer, map_region, base, result):
    lid = layer.get("id") or "grid"
    path = _path(layer.get("grid"), base)
    region = _region(layer.get("region") or map_region)
    entry = {"id": lid, "type": layer.get("type"), "status": "unverified"}
    if path is None:
        entry["reason"] = "missing grid path"
        result["layers"].append(entry)
        return
    full, err = _grdinfo(path)
    if full is None:
        entry["reason"] = err
        result["layers"].append(entry)
        return
    display, display_err = _grdinfo(path, region=region)
    overlap = _overlap_frac(region, display) if display else 0.0
    stats = display or full
    entry.update({
        "status": "checked", "region": region,
        "grid_region": [full["w"], full["e"], full["s"], full["n"]],
        "display_region": ([stats["w"], stats["e"], stats["s"], stats["n"]]
                           if display else None),
        "overlap_frac": round(overlap, 4),
        "zmin": stats["zmin"], "zmax": stats["zmax"],
        "nx": stats["nx"], "ny": stats["ny"], "n_nan": stats["n_nan"],
    })
    if not display and display_err:
        entry["display_note"] = display_err
        overlap = 0.0
    if overlap < GRID_OVERLAP_MIN:
        _add_warning(result, lid,
                     f"网格只覆盖显示区的 {overlap:.0%}；地图可能大面积空白",
                     f">= {GRID_OVERLAP_MIN:.0%}", f"{overlap:.0%}")
    if display:
        total = max(display["nx"] * display["ny"], 1)
        nan_frac = display["n_nan"] / total
        entry["nan_frac"] = round(nan_frac, 4)
        if layer.get("_oblique"):
            entry["nan_note"] = "skipped for oblique display rectangle"
        elif nan_frac > NAN_FRAC_MAX:
            _add_warning(result, lid,
                         f"显示区 {nan_frac:.0%} 网格节点为 NaN；检查掩膜/海陆覆盖",
                         f"<= {NAN_FRAC_MAX:.0%}", f"{nan_frac:.0%}")
        cpt = _cpt_range(layer.get("cmap"))
        if cpt:
            span = max(cpt[1] - cpt[0], 1e-12)
            # float32 grids can exceed a CPT edge by ~1e-7 (e.g. a normalized
            # field storing 3.0000002); that is rounding, not saturation.
            eps = max(span * 1e-5, 1e-6)
            entry["cpt_range"] = list(cpt)
            if display["zmin"] < cpt[0] - eps or display["zmax"] > cpt[1] + eps:
                _add_warning(result, lid,
                             f"数据范围 {display['zmin']:.6g}..{display['zmax']:.6g} "
                             f"超出 CPT {cpt[0]:.6g}..{cpt[1]:.6g}，会出现饱和色；"
                             f"扩 CPT 覆盖数据，或在色标上声明 triangles=true "
                             f"显式表达 under/over",
                             "CPT 覆盖数据范围，或 colorbar.triangles 标注端点",
                             list(cpt))
    result["layers"].append(entry)


def _audit_table(layer, map_region, base, result, kind="table"):
    lid = layer.get("id") or kind
    path = _path(layer.get("data"), base)
    region = _region(layer.get("region") or map_region)
    entry = {"id": lid, "type": layer.get("type"), "status": "unverified"}
    if path is None or region is None:
        entry["reason"] = "missing data path or numeric region"
        result["layers"].append(entry)
        return
    table_path = str(path)
    header = _has_header(table_path)
    info, err = _table_info(table_path, header)
    if info is None:
        entry["reason"] = err
        result["layers"].append(entry)
        return
    inside, err_in = _table_count(table_path, region, header, reverse=False)
    outside, err_out = _table_count(table_path, region, header, reverse=True)
    if inside is None or outside is None:
        entry["reason"] = err_in or err_out
        result["layers"].append(entry)
        return
    total = inside + outside
    out_frac = outside / total if total else 0.0
    entry.update({
        "status": "checked", "region": region,
        "data_extent": info, "inside": inside, "outside": outside,
        "outside_frac": round(out_frac, 4), "header": header,
    })
    if inside == 0:
        _add_warning(result, lid, "表格数据没有任何记录落在 region 内",
                     ">= 1 条区内记录", 0)
    elif out_frac > TABLE_OUTSIDE_MAX:
        _add_warning(result, lid,
                     f"{out_frac:.0%} 表格记录落在 region 外；检查坐标列/投影/范围",
                     f"<= {TABLE_OUTSIDE_MAX:.0%}", f"{out_frac:.0%}")
    result["layers"].append(entry)


def _audit_meca(layer, map_region, result):
    lid = layer.get("id") or "meca"
    region = _region(layer.get("region") or map_region)
    spec = layer.get("event", layer.get("spec"))
    lon = lat = None
    if isinstance(spec, dict):
        lon, lat = spec.get("longitude"), spec.get("latitude")
    elif isinstance(spec, (list, tuple)) and len(spec) >= 2:
        lon, lat = spec[-2], spec[-1]
    entry = {"id": lid, "type": "meca", "status": "unverified"}
    if region is None or not isinstance(lon, (int, float)) or not isinstance(lat, (int, float)):
        entry["reason"] = "missing event coordinates or region"
        result["layers"].append(entry)
        return
    inside = region[0] <= lon <= region[1] and region[2] <= lat <= region[3]
    entry.update({"status": "checked", "region": region,
                  "data_extent": [lon, lon, lat, lat],
                  "inside": 1 if inside else 0, "outside": 0 if inside else 1,
                  "outside_frac": 0.0 if inside else 1.0})
    if not inside:
        _add_warning(result, lid, "震源机制位置不在 region 内",
                     f"{region}", [lon, lat])
    result["layers"].append(entry)


def audit(plan_path):
    plan_path = pathlib.Path(plan_path).resolve()
    plan = json.loads(plan_path.read_text())
    base = plan_path.parent
    m = plan.get("map") or {}
    map_region = m.get("region")
    projection = str(m.get("projection") or "")
    oblique = bool(m.get("oblique")) or projection.startswith(("Oa", "OA"))
    result = {"schema_version": 1, "plan_sha256": sha256(plan_path),
              "thresholds": {"grid_overlap_min": GRID_OVERLAP_MIN,
                             "nan_frac_max": NAN_FRAC_MAX,
                             "table_outside_max": TABLE_OUTSIDE_MAX},
              "layers": [], "warnings": []}
    for layer in _walk_layers(plan):
        kind = layer.get("type")
        if kind in {"grdimage", "grdview"}:
            layer = dict(layer)
            layer["_oblique"] = oblique
            _audit_grid(layer, map_region, base, result)
        elif kind in {"plot", "categorical"}:
            _audit_table(layer, map_region, base, result)
        elif kind == "meca":
            _audit_meca(layer, map_region, result)
        elif kind in {"plot3d", "histogram", "raw"}:
            result["layers"].append({
                "id": layer.get("id") or kind, "type": kind,
                "status": "unverified",
                "reason": "unsupported data-domain extraction in v1",
            })
        else:
            # coast/frame/text are not data layers; do not create noise.
            continue
    if (m.get("color_layers") or 0) > 0 and not any(
            entry.get("status") == "checked" and entry.get("type") in {"grdimage", "grdview"}
            for entry in result["layers"]):
        result["coverage"] = [{
            "kind": "DATA_DOMAIN", "status": "unverified",
            "reason": "color_layers declared but no grid domain was verifiable",
        }]
    else:
        checked = sum(entry.get("status") == "checked" for entry in result["layers"])
        unverified = sum(entry.get("status") == "unverified" for entry in result["layers"])
        result["coverage"] = [{"kind": "DATA_DOMAIN", "status": "checked",
                               "checked_layers": checked,
                               "unverified_layers": unverified}]
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", default="build/domain_audit.json")
    args = ap.parse_args()
    result = audit(args.plan)
    pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(args.out).write_text(json.dumps(
        result, ensure_ascii=False, indent=2))
    print(f"data domain: {len(result['layers'])} layers, "
          f"{len(result['warnings'])} warning(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
