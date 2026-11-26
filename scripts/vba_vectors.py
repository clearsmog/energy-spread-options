"""Write the test vectors the VBA functions are checked against.

    uv run python scripts/vba_vectors.py

Each row of ``tests/vba_vectors.csv`` holds inputs and the Python values of
KirkSpread, KirkDelta1, KirkDelta2 and KirkCorrSens.
"""

from __future__ import annotations

import csv
from pathlib import Path

from energy_spread_options.greeks import kirk_greeks

ROOT = Path(__file__).resolve().parents[1]

VECTORS = [
    (139.369, 77.35, 62.0, 0.267, 0.253, 0.883, 0.427, 0.983, "call"),
    (139.369, 77.35, 78.0, 0.267, 0.253, 0.883, 0.427, 0.983, "call"),
    (110.359, 77.35, 33.0, 0.245, 0.253, 0.936, 0.427, 0.983, "put"),
    (20.43, 2.849, 17.5, 0.492, 0.171, 0.226, 0.345, 0.986, "call"),
    (20.43, 2.849, 17.5, 0.492, 0.171, 0.226, 0.345, 0.986, "put"),
    (30.0, 25.0, 0.0, 0.5, 0.4, 0.6, 1.5, 0.97, "call"),
    (9.0, 10.0, 5.0, 0.6, 0.5, 0.99, 1.0, 1.0, "call"),
    (30.0, 12.0, 10.0, 0.55, 0.45, 0.7, 1.0, 0.97, "put"),
]


def main() -> None:
    path = ROOT / "tests" / "vba_vectors.csv"
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["F1", "F2", "K", "vol1", "vol2", "rho", "T", "df", "kind", "price", "delta1", "delta2", "corr_sens"]
        )
        for v in VECTORS:
            g = kirk_greeks(*v[:8], kind=v[8])
            writer.writerow([*v, *(repr(float(g[x])) for x in ("price", "delta1", "delta2", "corr"))])
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
