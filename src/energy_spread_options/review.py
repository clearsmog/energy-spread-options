"""Model review tools: approximation error maps and Kirk-implied correlation."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from .pricing import bachelier, bjerksund_stensland, exact, kirk, kirk_swapped

APPROXIMATIONS = {
    "kirk": kirk,
    "kirk_swapped": kirk_swapped,
    "bjerksund_stensland": bjerksund_stensland,
    "bachelier": bachelier,
}


def errors(f1, f2, k, s1, s2, rho, t, df=1.0, kind="call") -> dict:
    """Error of each approximation against the exact integral, one option."""
    ref = exact(f1, f2, k, s1, s2, rho, t, df, kind)
    row = {"f1": f1, "f2": f2, "k": k, "s1": s1, "s2": s2, "rho": rho, "t": t, "exact": ref}
    for name, fn in APPROXIMATIONS.items():
        try:
            value = fn(f1, f2, k, s1, s2, rho, t, df, kind)
        except ValueError:
            value = np.nan
        row[name] = value
        row[f"{name}_abs"] = value - ref
        row[f"{name}_rel"] = (value - ref) / ref if ref > 0 else np.nan
    return row


def error_grid(f2, s1, s2, t, strikes_over_f2, rhos, moneyness=0.0, df=1.0, kind="call") -> pd.DataFrame:
    """Errors over a (K / F2, rho) grid.

    ``moneyness`` is ln(F1 / (F2 + K)): 0 is at the money in Kirk's variables,
    negative is out of the money for a call.
    """
    rows = []
    for kf in strikes_over_f2:
        k = kf * f2
        f1 = (f2 + k) * float(np.exp(moneyness))
        for rho in rhos:
            row = errors(f1, f2, k, s1, s2, float(rho), t, df, kind)
            row["k_over_f2"] = kf
            row["moneyness"] = moneyness
            rows.append(row)
    return pd.DataFrame(rows)


def kirk_implied_correlation(price, f1, f2, k, s1, s2, t, df=1.0, kind="call"):
    """The correlation that makes Kirk's formula match ``price``; NaN if none exists."""

    def gap(rho: float) -> float:
        return kirk(f1, f2, k, s1, s2, rho, t, df, kind) - price

    lo, hi = -0.999999, 0.999999
    if gap(lo) * gap(hi) > 0:
        return float("nan")
    return float(brentq(gap, lo, hi, xtol=1e-12))


def implied_correlation_skew(f1, f2, s1, s2, rho, t, strikes, df=1.0) -> pd.DataFrame:
    """Exact prices at one flat correlation, read back through Kirk's formula."""
    rows = []
    for k in strikes:
        ref = exact(f1, f2, k, s1, s2, rho, t, df)
        rows.append(
            {
                "k": k,
                "exact": ref,
                "kirk": kirk(f1, f2, k, s1, s2, rho, t, df),
                "kirk_implied_rho": kirk_implied_correlation(ref, f1, f2, k, s1, s2, t, df),
                "true_rho": rho,
            }
        )
    return pd.DataFrame(rows)
