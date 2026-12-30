#!/usr/bin/env python3
"""Validate format contracts, docs, fixtures, and detector expectations."""
import argparse
import json
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
CONTRACT_ROOT = HERE.parent / "references" / "format-contracts"
REGISTRY = CONTRACT_ROOT / "contracts.json"
EXPECTED = CONTRACT_ROOT / "fixtures" / "expected.json"

from detect_format import detect  # noqa: E402


def smoke_render(fixtures):
    """Render representative fixture paths through PyGMT (optional dependency)."""
    try:
        import pygmt
    except Exception as exc:  # noqa: BLE001 - smoke is explicitly optional
        raise RuntimeError(f"PyGMT unavailable: {exc}") from exc

    fig = pygmt.Figure()
    fig.basemap(region=[119, 125, 29, 33], projection="M10c",
                frame=["af", "WSne"])
    fig.plot(data=str(fixtures / "multisegment.gmt"), pen="1p,red")
    fig.plot(data=str(fixtures / "categorical.gmt"), fill="lightgray",
             pen="0.5p,black")
    fig.grdimage(grid=str(fixtures / "tiny_grid.nc"), region=[0, 1, 0, 1],
                 projection="X3c/3c", cmap="geo")
    fig.meca(
        spec={
            "longitude": 103.1, "latitude": 30.2, "depth": 12,
            "strike": 210, "dip": 45, "rake": -90, "magnitude": 5.4,
        },
        scale="0.8c+m", region=[102, 104, 29, 31], projection="M3c",
    )
    with tempfile.TemporaryDirectory() as tmp:
        output = pathlib.Path(tmp) / "format-contract-smoke.pdf"
        fig.savefig(output)
        if not output.is_file() or output.stat().st_size == 0:
            raise RuntimeError("PyGMT smoke output was not created")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--smoke", action="store_true",
                    help="also render representative fixtures through PyGMT")
    args = ap.parse_args()

    data = json.loads(REGISTRY.read_text(encoding="utf-8"))
    contracts = data.get("contracts")
    if not isinstance(contracts, list) or not contracts:
        raise SystemExit(f"{REGISTRY}: contracts must be a non-empty list")
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    ids = [item.get("id") for item in contracts]
    if len(ids) != len(set(ids)):
        raise SystemExit("duplicate contract id")

    required = {"id", "label", "extensions", "detect", "reader", "required_checks",
                "failure_modes", "plot_hint", "doc", "fixtures"}
    errors = []
    known_fixtures = set()
    for item in contracts:
        missing = required - set(item)
        if missing:
            errors.append(f"{item.get('id', '<unknown>')}: missing {sorted(missing)}")
        doc = CONTRACT_ROOT / item.get("doc", "").removeprefix("format-contracts/")
        if not doc.is_file():
            errors.append(f"{item['id']}: missing doc {doc}")
        for fixture in item.get("fixtures", []):
            path = CONTRACT_ROOT / fixture
            known_fixtures.add(path.name)
            if not path.is_file():
                errors.append(f"{item['id']}: missing fixture {path}")

    for filename, contract_id in expected.items():
        path = CONTRACT_ROOT / "fixtures" / filename
        if contract_id not in ids:
            errors.append(f"{filename}: unknown contract {contract_id}")
        if not path.is_file():
            errors.append(f"{filename}: missing expected fixture")
            continue
        result = detect(path)
        if result["contract_id"] != contract_id:
            errors.append(
                f"{filename}: expected {contract_id}, detected {result['contract_id']}"
            )
        elif args.verbose:
            print(f"PASS {filename:20s} -> {contract_id} ({result['confidence']:.2f})")

    extra = known_fixtures - set(expected)
    if extra:
        errors.append(f"fixtures not covered by expected.json: {sorted(extra)}")

    if errors:
        for error in errors:
            print(f"FAIL {error}", file=sys.stderr)
        return 1
    print(f"PASS format contracts: {len(contracts)} contracts, {len(expected)} fixtures")
    if args.smoke:
        try:
            smoke_render(CONTRACT_ROOT / "fixtures")
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL PyGMT smoke: {exc}", file=sys.stderr)
            return 1
        print("PASS PyGMT smoke: gmt-segments, grdimage, OGR/GMT, meca")
    return 0


if __name__ == "__main__":
    sys.exit(main())
