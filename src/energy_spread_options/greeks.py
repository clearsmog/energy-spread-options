"""Sensitivities of a spread option.

``kirk_greeks`` is closed form. ``bump_greeks`` bumps any pricer and is run on
the exact integral to give model-independent benchmark numbers.

Units: delta per 1.00 move in a future, vega per one vol point (0.01), the
correlation sensitivity per 0.01 of correlation.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import log, sqrt

from .pricing import N, exact, kirk_vol, n


@dataclass(frozen=True)
class Greeks:
    price: float
    delta1: float
    delta2: float
    gamma11: float
    gamma22: float
    gamma12: float
    vega1: float
    vega2: float
    corr: float

    def as_dict(self) -> dict:
        return asdict(self)


def kirk_greeks(f1, f2, k, s1, s2, rho, t, df=1.0, kind="call") -> dict:
    """Closed-form price, deltas, vegas and correlation sensitivity under Kirk.

    The short-leg delta is not just -df * N(d2): Kirk's vol depends on F2
    through w = F2 / (F2 + K), which adds a second term whenever K != 0.
    """
    a = f2 + k
    if a <= 0:
        raise ValueError("Kirk's approximation is undefined for F2 + K <= 0")
    w = f2 / a
    sig = kirk_vol(f2, k, s1, s2, rho)
    if t <= 0 or sig <= 0:
        raise ValueError("closed-form Greeks need t > 0 and a positive spread vol")
    rt = sqrt(t)
    d1 =(log(f1 / a) + 0.5 * sig * sig * t) / (sig * rt)
    d2 = d1 - sig * rt
    call = df * (f1 * N(d1) - a * N(d2))
    vs = df * f1 * n(d1) * rt  # d price / d sig
    dsig_df2 = (s2 * s2 * w - rho * s1 * s2) / sig * k / (a * a)
    delta1 = df * N(d1)
    delta2 = -df * N(d2) + vs * dsig_df2
    out = {
        "price": call,
        "delta1": delta1,
        "delta2": delta2,
        "delta2_naive": -df * N(d2),
        "gamma11": df * n(d1) / (f1 * sig * rt),
        "vega1": vs * (s1 - rho * s2 * w) / sig / 100,
        "vega2": vs * (s2 * w * w - rho * s1 * w) / sig / 100,
        "corr": -vs * s1 * s2 * w / sig / 100,
        "spread_vol": sig,
    }
    if kind == "put":
        out["price"] = call - df * (f1 - a)
        out["delta1"] = delta1 - df
        out["delta2"] = delta2 + df
        out["delta2_naive"] = out["delta2_naive"] + df
    elif kind != "call":
        raise ValueError("kind must be 'call' or 'put'")
    return out


def bump_greeks(f1, f2, k, s1, s2, rho, t, df=1.0, kind="call", pricer=exact, rel=1e-3) -> Greeks:
    """Central finite differences on any pricer (default: the exact integral)."""

    def p(a=f1, b=f2, v1=s1, v2=s2, r=rho):
        return pricer(a, b, k, v1, v2, r, t, df, kind)

    h1, h2 = rel * f1, rel * f2
    base = p()
    up1, dn1 = p(a=f1 + h1), p(a=f1 - h1)
    up2, dn2 = p(b=f2 + h2), p(b=f2 - h2)
    cross = (
        p(a=f1 + h1, b=f2 + h2) - p(a=f1 + h1, b=f2 - h2) - p(a=f1 - h1, b=f2 + h2) + p(a=f1 - h1, b=f2 - h2)
    ) / (4 * h1 * h2)
    dv = 1e-4
    dr = 1e-4
    if abs(rho) + dr <= 1:
        corr = (p(r=rho + dr) - p(r=rho - dr)) / (2 * dr)
    else:  # a central bump would leave [-1, 1]: one-sided, towards zero
        inside = rho - dr if rho > 0 else rho + dr
        corr = (base - p(r=inside)) / (rho - inside)
    return Greeks(
        price=base,
        delta1=(up1 - dn1) / (2 * h1),
        delta2=(up2 - dn2) / (2 * h2),
        gamma11=(up1 - 2 * base + dn1) / (h1 * h1),
        gamma22=(up2 - 2 * base + dn2) / (h2 * h2),
        gamma12=cross,
        vega1=(p(v1=s1 + dv) - p(v1=s1 - dv)) / (2 * dv) / 100,
        vega2=(p(v2=s2 + dv) - p(v2=s2 - dv)) / (2 * dv) / 100,
        corr=corr / 100,
    )
