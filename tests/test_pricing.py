"""Pricer tests: independent benchmark (QuantLib), limit cases, identities."""

from math import exp, log, sqrt

import pytest
import QuantLib as ql
from scipy.stats import norm

from energy_spread_options.pricing import (
    bachelier,
    bjerksund_stensland,
    exact,
    intrinsic,
    kirk,
    kirk_swapped,
    margrabe,
    monte_carlo,
)

# f1, f2, k, s1, s2, rho, t, df
CASES = [
    (110.0, 100.0, 5.0, 0.50, 0.40, 0.80, 1.0, exp(-0.03)),
    (139.0, 77.0, 62.0, 0.27, 0.25, 0.88, 0.42, 0.985),  # distillate crack
    (110.0, 77.0, 33.0, 0.25, 0.25, 0.94, 0.42, 0.985),  # gasoline crack
    (18.7, 2.8, 15.9, 0.60, 0.30, 0.33, 0.34, 0.988),  # TTF less 1.15 x Henry Hub
    (9.0, 10.0, 5.0, 0.60, 0.50, 0.99, 1.0, 1.0),  # out of the money, high correlation
]


def ql_price(engine_name, f1, f2, k, s1, s2, rho, t, df, kind="call"):
    today = ql.Date(2, 1, 2026)
    ql.Settings.instance().evaluationDate = today
    dc = ql.Actual365Fixed()
    days = int(round(t * 365))
    t_ql = days / 365
    rate = -log(df) / t_ql
    curve = ql.YieldTermStructureHandle(ql.FlatForward(today, rate, dc))

    def process(f, s):
        vol = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(today, ql.NullCalendar(), s, dc))
        return ql.BlackProcess(ql.QuoteHandle(ql.SimpleQuote(f)), curve, vol)

    p1, p2 = process(f1, s1), process(f2, s2)
    side = ql.Option.Call if kind == "call" else ql.Option.Put
    option = ql.BasketOption(
        ql.SpreadBasketPayoff(ql.PlainVanillaPayoff(side, k)), ql.EuropeanExercise(today + days)
    )
    option.setPricingEngine(getattr(ql, engine_name)(p1, p2, rho))
    return option.NPV(), t_ql


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("kind", ["call", "put"])
def test_kirk_matches_quantlib(case, kind):
    f1, f2, k, s1, s2, rho, t, df = case
    ref, t_ql = ql_price("KirkEngine", *case, kind=kind)
    assert kirk(f1, f2, k, s1, s2, rho, t_ql, df, kind) == pytest.approx(ref, abs=1e-10)


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("kind", ["call", "put"])
def test_bjerksund_stensland_matches_quantlib(case, kind):
    f1, f2, k, s1, s2, rho, t, df = case
    ref, t_ql = ql_price("BjerksundStenslandSpreadEngine", *case, kind=kind)
    assert bjerksund_stensland(f1, f2, k, s1, s2, rho, t_ql, df, kind) == pytest.approx(ref, abs=1e-10)


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("kind", ["call", "put"])
def test_exact_matches_quantlib_integration_engine(case, kind):
    f1, f2, k, s1, s2, rho, t, df = case
    ref, t_ql = ql_price("PearsonSpreadEngine", *case, kind=kind)
    assert exact(f1, f2, k, s1, s2, rho, t_ql, df, kind) == pytest.approx(ref, abs=1e-7)


@pytest.mark.parametrize("case", CASES)
def test_monte_carlo_within_three_standard_errors(case):
    f1, f2, k, s1, s2, rho, t, df = case
    mc = monte_carlo(f1, f2, k, s1, s2, rho, t, df, paths=200_000, seed=11)
    assert abs(mc.price - exact(f1, f2, k, s1, s2, rho, t, df)) < 3 * mc.stderr
    assert mc.stderr < mc.plain_stderr


def test_control_variate_is_exact_at_zero_strike():
    mc = monte_carlo(30.0, 25.0, 0.0, 0.5, 0.4, 0.6, 1.0, paths=20_000)
    assert mc.price == pytest.approx(margrabe(30.0, 25.0, 0.5, 0.4, 0.6, 1.0), abs=1e-9)
    assert mc.stderr < 1e-9


@pytest.mark.parametrize("fn", [kirk, bjerksund_stensland, exact])
def test_zero_strike_is_margrabe(fn):
    args = (30.0, 25.0, 0.5, 0.4, 0.6, 1.5)
    ref = margrabe(*args, df=0.97)
    assert fn(30.0, 25.0, 0.0, 0.5, 0.4, 0.6, 1.5, 0.97) == pytest.approx(ref, abs=1e-9)


@pytest.mark.parametrize("fn", [kirk, bjerksund_stensland, exact])
def test_zero_short_leg_vol_is_black76(fn):
    f1, f2, k, s1, t = 30.0, 12.0, 15.0, 0.45, 0.75
    strike = f2 + k
    sd = s1 * sqrt(t)
    d1 = (log(f1 / strike) + 0.5 * sd * sd) / sd
    black = f1 * norm.cdf(d1) - strike * norm.cdf(d1 - sd)
    assert fn(f1, f2, k, s1, 0.0, 0.3, t) == pytest.approx(black, abs=1e-9)


@pytest.mark.parametrize("fn", [kirk, bjerksund_stensland, exact, bachelier])
def test_zero_time_is_intrinsic(fn):
    assert fn(30.0, 12.0, 10.0, 0.5, 0.4, 0.5, 0.0, 0.9) == pytest.approx(intrinsic(30.0, 12.0, 10.0, 0.9))
    assert fn(20.0, 12.0, 10.0, 0.5, 0.4, 0.5, 0.0, 0.9, "put") == pytest.approx(
        intrinsic(20.0, 12.0, 10.0, 0.9, "put")
    )


@pytest.mark.parametrize("fn", [kirk, exact, bachelier])
@pytest.mark.parametrize("case", CASES)
def test_put_call_parity(fn, case):
    f1, f2, k, s1, s2, rho, t, df = case
    call = fn(f1, f2, k, s1, s2, rho, t, df, "call")
    put = fn(f1, f2, k, s1, s2, rho, t, df, "put")
    assert call - put == pytest.approx(df * (f1 - f2 - k), abs=1e-9)


def test_exact_leg_swap_identity():
    # call(F1, F2, K) = put(F2, F1, -K)
    call = exact(14.0, 10.0, 3.0, 0.6, 0.5, 0.7, 1.0)
    put = exact(10.0, 14.0, -3.0, 0.5, 0.6, 0.7, 1.0, kind="put")
    assert call == pytest.approx(put, abs=1e-9)


@pytest.mark.parametrize("fn", [kirk, bjerksund_stensland, exact, bachelier])
def test_homogeneous_of_degree_one(fn):
    base = fn(14.0, 10.0, 3.0, 0.6, 0.5, 0.7, 1.0)
    assert fn(42.0, 30.0, 9.0, 0.6, 0.5, 0.7, 1.0) == pytest.approx(3 * base, rel=1e-9)


@pytest.mark.parametrize("case", CASES)
def test_exact_respects_bounds_and_falls_with_correlation_and_strike(case):
    f1, f2, k, s1, s2, rho, t, df = case
    price = exact(f1, f2, k, s1, s2, rho, t, df)
    assert intrinsic(f1, f2, k, df) - 1e-9 <= price <= df * f1
    assert exact(f1, f2, k, s1, s2, min(rho + 0.05, 1.0), t, df) < price
    assert exact(f1, f2, k * 1.05, s1, s2, rho, t, df) < price


@pytest.mark.parametrize("case", CASES)
def test_bjerksund_stensland_is_a_lower_bound_for_calls(case):
    f1, f2, k, s1, s2, rho, t, df = case
    assert bjerksund_stensland(f1, f2, k, s1, s2, rho, t, df) <= exact(f1, f2, k, s1, s2, rho, t, df) + 1e-9


def test_bjerksund_stensland_can_be_negative_far_out_of_the_money_at_high_correlation():
    # the fixed exercise rule also exercises where the payoff is negative; QuantLib's engine agrees
    f2, k = 10.0, 1.0
    args = ((f2 + k) * exp(-0.25), f2, k, 0.30, 0.28, 0.99, 1.0, 1.0)
    value = bjerksund_stensland(*args)
    assert value == pytest.approx(-1.6857659653567645e-06, rel=1e-6)
    assert exact(*args) > 0
    ref, _ = ql_price("BjerksundStenslandSpreadEngine", *args)
    assert value == pytest.approx(ref, abs=1e-10)


def test_exact_handles_perfect_correlation_and_negative_total_strike():
    # rho = 1: no conditional variance, the inner value is a kinked payoff
    assert exact(12.0, 10.0, 1.0, 0.4, 0.4, 1.0, 1.0) == pytest.approx(
        monte_carlo(12.0, 10.0, 1.0, 0.4, 0.4, 1.0, 1.0, paths=400_000).plain_price, abs=5e-3
    )
    # F2 + K < 0: Kirk has no value, the integral still does
    price = exact(5.0, 10.0, -12.0, 0.5, 0.4, 0.3, 1.0)
    assert price > 5.0 - 10.0 + 12.0
    with pytest.raises(ValueError):
        kirk(5.0, 10.0, -12.0, 0.5, 0.4, 0.3, 1.0)


def test_swapping_legs_reduces_kirk_error_at_negative_strikes():
    args = (5.0, 10.0, -5.0, 0.6, 0.5, 0.3, 3.0)
    ref = exact(*args)
    assert abs(kirk_swapped(*args) - ref) < 0.25 * abs(kirk(*args) - ref)


def test_inputs_are_checked():
    with pytest.raises(ValueError):
        kirk(-1.0, 10.0, 1.0, 0.5, 0.4, 0.3, 1.0)
    with pytest.raises(ValueError):
        exact(10.0, 10.0, 1.0, 0.5, 0.4, 1.2, 1.0)
    with pytest.raises(ValueError):
        kirk(10.0, 10.0, 1.0, 0.5, 0.4, 0.3, 1.0, kind="straddle")
