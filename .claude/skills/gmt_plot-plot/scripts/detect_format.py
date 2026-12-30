#!/usr/bin/env python3
"""Detect a geoscience data file and return its format contract.

    python detect_format.py data/events.csv
    python detect_format.py data/geo.gmt --json
    python detect_format.py --list

The detector is intentionally conservative: extension alone is never enough
for a high-confidence result when a binary magic or text header can be read.
"""
import argparse
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
CONTRACT_ROOT = HERE.parent / "references" / "format-contracts"
REGISTRY = CONTRACT_ROOT / "contracts.json"


def load_registry(path=REGISTRY):
    data = json.loads(path.read_text(encoding="utf-8"))
    contracts = data.get("contracts")
    if not isinstance(contracts, list):
        raise ValueError(f"{path}: contracts must be a list")
    by_id = {item["id"]: item for item in contracts}
    if len(by_id) != len(contracts):
        raise ValueError(f"{path}: duplicate contract id")
    return data, by_id


def _prefix(path, size=4096):
    with path.open("rb") as handle:
        return handle.read(size)


def _text_prefix(path, size=65536):
    return _prefix(path, size).decode("utf-8-sig", errors="replace")


def _header_columns(text):
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith(">"):
            continue
        if "," in stripped:
            return "comma", [part.strip().strip('"') for part in stripped.split(",")]
        if "\t" in stripped:
            return "tab", [part.strip() for part in stripped.split("\t")]
        parts = re.split(r"\s+", stripped)
        return "whitespace", parts
    return "", []


def _has_header(text):
    delimiter, columns = _header_columns(text)
    if not columns:
        return False, delimiter, columns
    try:
        [float(value) for value in columns]
    except ValueError:
        return True, delimiter, columns
    return False, delimiter, columns


def _record(contract, confidence, evidence, path):
    return {
        "path": str(path),
        "contract_id": contract["id"],
        "label": contract.get("label", contract["id"]),
        "confidence": round(confidence, 2),
        "evidence": evidence,
        "reader": contract.get("reader", {}),
        "required_checks": contract.get("required_checks", []),
        "failure_modes": contract.get("failure_modes", []),
        "plot_hint": contract.get("plot_hint", ""),
        "doc": contract.get("doc", ""),
    }


def detect(path):
    path = pathlib.Path(path)
    if not path.is_file():
        raise FileNotFoundError(path)
    _, contracts = load_registry()
    prefix = _prefix(path)
    suffix = path.suffix.lower()
    text = ""
    if b"\x00" not in prefix[:1024] or prefix.startswith((b"CDF", b"\x89HDF")):
        text = _text_prefix(path)

    if prefix.startswith((b"CDF\x01", b"CDF\x02", b"\x89HDF")):
        return _record(contracts["netcdf"], 0.99, ["NetCDF/HDF5 magic"], path)
    if prefix.startswith((b"II*\x00", b"MM\x00*")):
        return _record(contracts["raster"], 0.99, ["TIFF magic"], path)
    if prefix.startswith(b"\x89PNG\r\n\x1a\n"):
        return _record(contracts["raster"], 0.99, ["PNG magic"], path)
    if prefix.startswith(b"\xff\xd8\xff"):
        return _record(contracts["raster"], 0.99, ["JPEG magic"], path)
    if prefix.startswith(b"\x00\x00\x27\x0a") or suffix == ".shp":
        return _record(contracts["vector"], 0.98, ["ESRI Shapefile magic"], path)
    if suffix in {".sac", ".mseed"}:
        return _record(contracts["waveform-phase"], 0.95, [f"{suffix} extension"], path)

    lowered = text.lower()
    if "# @d" in lowered or "# @h" in lowered:
        return _record(contracts["ogr-gmt"], 0.99, ["OGR/GMT @D/@H header"], path)
    if any(line.lstrip().startswith(">") for line in text.splitlines()):
        return _record(contracts["gmt-segments"], 0.98, ["multisegment '>' header"], path)

    if suffix in {".geojson", ".json"}:
        try:
            payload = json.loads(text)
        except Exception:
            payload = None
        top_type = payload.get("type") if isinstance(payload, dict) else None
        if top_type in {"FeatureCollection", "Feature", "GeometryCollection"}:
            return _record(contracts["vector"], 0.99,
                           [f"GeoJSON type={top_type}"], path)

    has_header, delimiter, columns = _has_header(text)
    names = {name.lower() for name in columns}
    evidence = []
    if has_header:
        evidence.append(f"header({delimiter})={columns}")
    if suffix:
        evidence.append(f"extension={suffix}")

    if names & {"time", "amplitude", "trace", "phase", "pick"} and (
        names & {"amplitude", "trace", "phase", "pick"}
    ):
        return _record(contracts["waveform-phase"], 0.95, evidence, path)
    if {"strike", "dip", "rake"} <= names:
        return _record(contracts["meca"], 0.97, evidence, path)
    if names & {"station", "site", "name"} and names & {
        "ve", "vn", "vu", "east", "north", "up", "vel_e", "vel_n"
    }:
        return _record(contracts["gnss"], 0.97, evidence, path)
    if names & {"longitude", "lon", "long", "x"} and names & {
        "latitude", "lat", "y"
    } and names & {"depth", "magnitude", "mag", "event", "event_id", "time"}:
        return _record(contracts["seismicity"], 0.94, evidence, path)

    if suffix in {".gmt", ".dat"}:
        return _record(contracts["gmt-segments"], 0.62,
                       evidence + ["no explicit '>' header; verify before plotting"], path)
    if has_header or delimiter in {"comma", "tab"}:
        return _record(contracts["tabular"], 0.80 if has_header else 0.70,
                       evidence, path)
    if delimiter == "whitespace" and len(columns) >= 2:
        return _record(contracts["tabular"], 0.75,
                       evidence + ["numeric whitespace table"], path)
    return _record(contracts["tabular"], 0.55,
                   evidence + ["plain text fallback; inspect header/columns manually"], path)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path", nargs="?", help="data file to detect")
    ap.add_argument("--json", action="store_true", help="emit JSON")
    ap.add_argument("--list", action="store_true", help="list registered contracts")
    args = ap.parse_args()

    if args.list:
        data, _ = load_registry()
        for contract in data["contracts"]:
            print(f"{contract['id']:16s} {contract.get('label', '')}")
        return 0
    if not args.path:
        ap.error("path is required unless --list is used")

    try:
        result = detect(args.path)
    except Exception as exc:  # noqa: BLE001 - exact error is useful at the CLI
        print(f"detect_format: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"contract: {result['contract_id']}")
        print(f"label:    {result['label']}")
        print(f"confidence: {result['confidence']:.2f}")
        print(f"evidence: {'; '.join(result['evidence'])}")
        print(f"reader:   {result['reader'].get('preferred', '')}")
        print(f"doc:      {result['doc']}")
        print(f"plot:     {result['plot_hint']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
