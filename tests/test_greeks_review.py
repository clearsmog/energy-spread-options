"""Greeks against bumps, and the review tools."""

import numpy as np
import pytest

from energy_spread_options.greeks import bump_greeks, kirk_greeks
from energy_spread_options.pricing import exact, kirk
from energy_spread_options.review import error_grid, implied_correlation_skew, kirk_implied_correlation

ARGS = (30.0, 12.0, 10.0, 0.55, 0.45, 0.70, 1.0, 0.97)


@pytest.mark.parametrize("kind", ["call", "put"])
def test_kirk_closed_form_greeks_match_bumped_kirk(kind):
    closed = kirk_greeks(*ARGS, kind=kind)
    bumped = bump_greeks(*ARGS, kind=kind, pricer=kirk, rel=1e-4)
    for name in ("price", "delta1", "delta2", "vega1", "vega2", "corr"):
        assert closed[name] == pytest.approx(getattr(bumped, name), rel=1e-5, abs=1e-8), name
    assert closed["gamma11"] == pytest.approx(bumped.gamma11, rel=1e-4)


def test_naive_short_leg_delta_is_wrong_when_strike_is_not_zero():
    g = kirk_greeks(*ARGS)
    assert abs(g["delta2"] - g["delta2_naive"]) > 0.01
    zero_strike = kirk_greeks(30.0, 12.0, 0.0, 0.55, 0.45, 0.70, 1.0)
    assert zero_strike["delta2"] == pytest.approx(zero_strike["delta2_naive"], abs=1e-12)


def test_spread_option_is_short_correlation_for_calls_and_puts():
    assert kirk_greeks(*ARGS)["corr"] < 0
    assert kirk_greeks(*ARGS, kind="put")["corr"] == pytest.approx(kirk_greeks(*ARGS)["corr"])
    assert bump_greeks(*ARGS).corr < 0


def test_exact_greeks_signs_and_cross_gamma():
    g = bump_greeks(*ARGS)
    assert 0 < g.delta1 < 1 and -1 < g.delta2 < 0
    assert g.gamma11 > 0 and g.gamma22 > 0 and g.gamma12 < 0
    assert g.vega1 > 0


def test_short_leg_vega_can_be_negative():
    # raising the short leg's vol lowers spread vol when rho * s1 > s2 * w
    assert kirk_greeks(30.0, 12.0, 10.0, 0.6, 0.2, 0.9, 1.0)["vega2"] < 0


def test_error_grid_is_zero_at_zero_strike_and_grows_with_correlation():
    grid = error_grid(10.0, 0.6, 0.5, 1.0, [0.0, 0.5], [0.3, 0.9, 0.99], moneyness=-0.3)
    zero = grid[grid.k_over_f2 == 0.0]
    assert np.allclose(zero.kirk_rel, 0.0, atol=1e-9)
    half = grid[grid.k_over_f2 == 0.5].sort_values("rho")
    assert half.kirk_rel.abs().is_monotonic_increasing
    assert half.kirk_rel.iloc[-1] > 0.05


def test_kirk_implied_correlation_recovers_its_own_input():
    price = kirk(14.0, 10.0, 2.0, 0.6, 0.5, 0.8, 1.0)
    assert kirk_implied_correlation(price, 14.0, 10.0, 2.0, 0.6, 0.5, 1.0) == pytest.approx(0.8, abs=1e-8)


def test_kirk_manufactures_a_correlation_skew():
    skew = implied_correlation_skew(14.0, 10.0, 0.6, 0.5, 0.9, 1.0, [0.0, 5.0, 10.0, 20.0])
    assert skew.kirk_implied_rho.iloc[0] == pytest.approx(0.9, abs=1e-8)
    assert skew.kirk_implied_rho.iloc[2] > 0.92
    assert np.isnan(skew.kirk_implied_rho.iloc[3])  # no correlation in (-1, 1) fits


def test_exact_is_the_reference_in_error_rows():
    grid = error_grid(10.0, 0.6, 0.5, 1.0, [0.5], [0.5])
    row = grid.iloc[0]
    assert row.exact == pytest.approx(exact(row.f1, row.f2, row.k, 0.6, 0.5, 0.5, 1.0))


def test_bumped_correlation_sensitivity_is_one_sided_at_perfect_correlation():
    for rho in (1.0, -1.0):
        g = bump_greeks(12.0, 10.0, 1.0, 0.4, 0.3, rho, 1.0)
        assert np.isfinite(g.corr) and g.corr < 0


def test_closed_form_greeks_reject_zero_time_and_zero_spread_vol():
    with pytest.raises(ValueError):
        kirk_greeks(12.0, 10.0, 1.0, 0.4, 0.4, 0.5, 0.0)
    with pytest.raises(ValueError):
        kirk_greeks(12.0, 10.0, 0.0, 0.4, 0.4, 1.0, 1.0)
