"""European spread options on two futures.

Payoff of a call: max(F1(T) - F2(T) - K, 0). Both futures are driftless
lognormal under the pricing measure, dFi/Fi = si dWi, with correlation rho
between the two Brownian motions (Wiener processes). ``df`` is the discount
factor from the payment date to today.

A ratio spread F1 - h*F2 - K (a 1.15 x Henry Hub leg, a crack ratio) is priced
by passing ``h * F2`` as the second future: scaling a lognormal by a constant
leaves its volatility unchanged.

Pricers
-------
margrabe            exact, K = 0 only
kirk                Kirk's approximation: F2 + K treated as one lognormal
bjerksund_stensland Bjerksund and Stensland's closed form, never above the exact price
exact               one-dimensional integral of a Black formula: the benchmark
bachelier           normal model on the spread, absolute vols si * Fi
monte_carlo         terminal simulation, antithetic, Margrabe control variate
"""

from __future__ import annotations

from dataclasses import dataclass
from math import exp, log, sqrt

import numpy as np
from scipy import integrate
from scipy.stats import norm

N = norm.cdf
n = norm.pdf


def _sign(kind: str) -> int:
    if kind not in ("call", "put"):
        raise ValueError("kind must be 'call' or 'put'")
    return 1 if kind == "call" else -1


def _check(f1: float, f2: float, s1: float, s2: float, rho: float, t: float) -> None:
    if f1 <= 0 or f2 <= 0:
        raise ValueError("futures prices must be positive")
    if s1 < 0 or s2 < 0 or t < 0:
        raise ValueError("vols and time must be non-negative")
    if not -1.0 <= rho <= 1.0:
        raise ValueError("rho must be in [-1, 1]")


def intrinsic(f1, f2, k, df=1.0, kind="call"):
    return df * max(_sign(kind) * (f1 - f2 - k), 0.0)


def _black(f: float, a: float, sd: float, cp: int) -> float:
    """Undiscounted Black value of cp * (F - A) with total standard deviation sd."""
    if sd <= 0:
        return max(cp * (f - a), 0.0)
    d1 = (log(f / a) + 0.5 * sd * sd) / sd
    return cp * (f * N(cp * d1) - a * N(cp * (d1 - sd)))


def margrabe(f1, f2, s1, s2, rho, t, df=1.0, kind="call"):
    """Exchange option, K = 0. Exact."""
    _check(f1, f2, s1, s2, rho, t)
    sd = sqrt(max(s1 * s1 + s2 * s2 - 2 * rho * s1 * s2, 0.0) * t)
    return df * _black(f1, f2, sd, _sign(kind))


def kirk_vol(f2, k, s1, s2, rho):
    """Kirk's spread volatility: s2 is scaled by w = F2 / (F2 + K)."""
    w = f2 / (f2 + k)
    return sqrt(max(s1 * s1 - 2 * rho * s1 * s2 * w + s2 * s2 * w * w, 0.0))


def kirk(f1, f2, k, s1, s2, rho, t, df=1.0, kind="call"):
    """Kirk's approximation. Needs F2 + K > 0."""
    _check(f1, f2, s1, s2, rho, t)
    a = f2 + k
    if a <= 0:
        raise ValueError("Kirk's approximation is undefined for F2 + K <= 0")
    return df * _black(f1, a, kirk_vol(f2, k, s1, s2, rho) * sqrt(t), _sign(kind))


def kirk_swapped(f1, f2, k, s1, s2, rho, t, df=1.0, kind="call"):
    """Kirk with the strike always added to a leg with a positive sign.

    call(F1, F2, K) = put(F2, F1, -K). For K < 0 the direct formula shifts the
    wrong leg; swapping the legs removes most of that error.
    """
    if k >= 0:
        return kirk(f1, f2, k, s1, s2, rho, t, df, kind)
    other = "put" if kind == "call" else "call"
    return kirk(f2, f1, -k, s2, s1, rho, t, df, other)


def bjerksund_stensland(f1, f2, k, s1, s2, rho, t, df=1.0, kind="call"):
    """Bjerksund-Stensland closed form (as in QuantLib's spread engine).

    It is the exact value of exercising when F1(T) >= a * F2(T)^b / E[F2(T)^b],
    with a = F2 + K and b = F2 / (F2 + K) fixed in advance (the rule Kirk's
    formula implies). No fixed rule beats exercising when the payoff is
    positive, so the value is never above the true price, for calls and puts.

    The rule also exercises on some paths where the payoff is negative. Far
    out of the money at high correlation those paths dominate and the formula
    returns a negative price. It is not floored here: the port stays faithful
    to the published formula and to QuantLib. Use ``exact`` in that region.
    """
    _check(f1, f2, s1, s2, rho, t)
    a = f2 + k
    if a <= 0:
        raise ValueError("the Bjerksund-Stensland formula needs F2 + K > 0")
    cp = _sign(kind)
    b = f2 / a
    v1, v2, c12 = s1 * s1 * t, s2 * s2 * t, rho * s1 * s2 * t
    sd = sqrt(max(v1 + b * b * v2 - 2 * b * c12, 0.0))
    if sd <= 0:
        return intrinsic(f1, f2, k, df, kind)
    lg = log(f1 / a)
    d1 = (lg + 0.5 * v1 + 0.5 * b * b * v2 - b * c12) / sd
    d2 = (lg - 0.5 * v1 + v2 * b * (0.5 * b - 1) + c12) / sd
    d3 = (lg - 0.5 * v1 + 0.5 * b * b * v2) / sd
    return df * cp * (f1 * N(cp * d1) - f2 * N(cp * d2) - k * N(cp * d3))


def exact(f1, f2, k, s1, s2, rho, t, df=1.0, kind="call", tol=1e-12):
    """Benchmark price: condition on the short leg, integrate a Black formula.

    Given the normal draw z behind F2(T), F1(T) is lognormal with forward
    M1(z) and standard deviation s1 * sqrt((1 - rho^2) T), so the inner
    expectation is a Black call with strike F2(T) + K. One Gaussian integral
    over z remains. Works for any K, including F2 + K <= 0.
    """
    _check(f1, f2, s1, s2, rho, t)
    if t == 0 or (s1 == 0 and s2 == 0):
        return intrinsic(f1, f2, k, df, kind)
    rt = sqrt(t)
    sc = s1 * sqrt(max(1 - rho * rho, 0.0)) * rt

    def inner(z: float) -> float:
        f2t = f2 * exp(-0.5 * s2 * s2 * t + s2 * rt * z)
        m1 = f1 * exp(rho * s1 * rt * z - 0.5 * rho * rho * s1 * s1 * t)
        strike = f2t + k
        if strike <= 0:
            value = m1 - strike
        else:
            value = _black(m1, strike, sc, 1)
        return value * n(z)

    # the integrand has a kink where the call goes in the money when sc == 0
    call, _ = integrate.quad(inner, -10, 10, epsabs=tol, epsrel=tol, limit=400)
    call *= df
    if kind == "call":
        return call
    _sign(kind)
    return call - df * (f1 - f2 - k)


def bachelier(f1, f2, k, s1, s2, rho, t, df=1.0, kind="call"):
    """Normal model on the spread, with absolute vols si * Fi (a crude mapping)."""
    _check(f1, f2, s1, s2, rho, t)
    cp = _sign(kind)
    a1, a2 = s1 * f1, s2 * f2
    sd = sqrt(max(a1 * a1 + a2 * a2 - 2 * rho * a1 * a2, 0.0) * t)
    m = f1 - f2 - k
    if sd <= 0:
        return df * max(cp * m, 0.0)
    d = m / sd
    return df * (cp * m * N(cp * d) + sd * n(d))


@dataclass(frozen=True)
class McResult:
    price: float
    stderr: float
    plain_price: float
    plain_stderr: float
    paths: int

    @property
    def variance_ratio(self) -> float:
        """How many times fewer paths the control variate needs for the same error."""
        return (self.plain_stderr / self.stderr) ** 2 if self.stderr > 0 else float("inf")


def monte_carlo(f1, f2, k, s1, s2, rho, t, df=1.0, kind="call", paths=200_000, seed=7):
    """Terminal simulation of two correlated geometric Brownian motions.

    ``paths`` antithetic pairs. The control variate is the K = 0 exchange
    payoff, whose exact value is Margrabe's formula. No time stepping is
    needed for a European payoff on lognormal futures.
    """
    _check(f1, f2, s1, s2, rho, t)
    cp = _sign(kind)
    rng = np.random.default_rng(seed)
    z1 = rng.standard_normal(paths)
    z2 = rho * z1 + sqrt(max(1 - rho * rho, 0.0)) * rng.standard_normal(paths)
    rt = sqrt(t)

    def terminal(sign: float):
        a = f1 * np.exp(-0.5 * s1 * s1 * t + s1 * rt * sign * z1)
        b = f2 * np.exp(-0.5 * s2 * s2 * t + s2 * rt * sign * z2)
        return a, b

    a_up, b_up = terminal(1.0)
    a_dn, b_dn = terminal(-1.0)
    pay = 0.5 * (np.maximum(cp * (a_up - b_up - k), 0) + np.maximum(cp * (a_dn - b_dn - k), 0))
    ctrl = 0.5 * (np.maximum(cp * (a_up - b_up), 0) + np.maximum(cp * (a_dn - b_dn), 0))
    ctrl_exact = margrabe(f1, f2, s1, s2, rho, t, 1.0, kind)

    plain = df * pay.mean()
    plain_se = df * pay.std(ddof=1) / sqrt(paths)
    cov = np.cov(pay, ctrl)
    beta = cov[0, 1] / cov[1, 1] if cov[1, 1] > 0 else 0.0
    adj = pay - beta * (ctrl - ctrl_exact)
    return McResult(df * adj.mean(), df * adj.std(ddof=1) / sqrt(paths), plain, plain_se, paths)


PRICERS = {
    "kirk": kirk,
    "kirk_swapped": kirk_swapped,
    "bjerksund_stensland": bjerksund_stensland,
    "exact": exact,
    "bachelier": bachelier,
}
