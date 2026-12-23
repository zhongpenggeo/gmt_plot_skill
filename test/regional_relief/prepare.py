#!/usr/bin/env python3
"""Build the synthetic relief grid this case needs (no network, deterministic).

A Gaussian bump centred at 115E/14N plus a smaller one, 0-4000 m.
"""
import pathlib
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
BUILD = HERE / "build"


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    out = BUILD / "relief.nc"
    subprocess.check_call([
        "gmt", "grdmath",
        "-R105/125/3/25", "-I0.05",
        "X", "115", "SUB", "2", "POW",
        "Y", "14", "SUB", "2", "POW", "ADD", "SQRT",
        "7", "DIV", "NEG", "EXP", "2600", "MUL",
        "X", "118", "SUB", "2", "POW",
        "Y", "8", "SUB", "2", "POW", "ADD", "SQRT",
        "4", "DIV", "NEG", "EXP", "1200", "MUL",
        "ADD",
        "=", str(out),
    ])
    print(f"prepared {out}")


if __name__ == "__main__":
    main()