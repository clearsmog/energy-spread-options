"""Unit conversions in cases.py and the risk functions of scripts/run_review.py.

Expected values are worked out by hand or from Black-76, not from the code under test.
"""

import importlib.util
from datetime import date
from math import exp, log, sqrt
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm

from energy_spread_options import cases
from energy_spread_options.cases import CASES, EURUSD_FUTURES, Case, eurusd_forward, leg_prices

spec = importlib.util.spec_from_file_location(
    "run_review", Path(__file__).resolve().parents[1] / "scripts" / "run_review.py"
)
rr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rr)

DAYS = pd.to_datetime(["2026-11-23", "2026-11-24", "2026-11-25"])


def case(**changes) -> Case:
    base = dict(key="test", name="test", leg1="long", leg2="short", ticker1="ONE", ticker2="TWO", ratio=1.0,
                unit="USD", strike_step=1.0, volume=1000, expiry=date(2027, 4, 30))
    return Case(**(base | changes))


def fake_closes(monkeypatch, closes: dict, fx: pd.Series | None = None) -> None:
    monkeypatch.setattr(cases, "contract_close", lambda ticker, refresh=False: closes[ticker])
    monkeypatch.setattr(cases, "ecb_eurusd", lambda refresh=False: fx)


def test_product_leg_is_converted_from_usd_per_gallon_at_42_gallons_a_barrel(monkeypatch):
    fake_closes(monkeypatch, {"ONE": pd.Series([2.5, 2.5, 3.0], DAYS), "TWO": pd.Series([70.0, 71.0, 72.0], DAYS)})
    frame = leg_prices(case(leg1_per_gallon=True))
    assert frame.leg1.tolist() == pytest.approx([105.0, 105.0, 126.0])  # 2.5 x 42, 3.0 x 42
    assert frame.leg2.tolist() == pytest.approx([70.0, 71.0, 72.0])
    assert frame.spread.tolist() == pytest.approx([35.0, 34.0, 54.0])


def fx_futures(near: list, far: list, days=DAYS) -> dict:
    return {"6EH27.CME": pd.Series(near, days, name="6EH27.CME"), "6EM27.CME": pd.Series(far, days, name="6EM27.CME")}


def test_eurusd_forward_interpolates_the_two_futures_in_the_log_by_calendar_days(monkeypatch):
    fake_closes(monkeypatch, fx_futures([1.10] * 3, [1.12] * 3))
    # 15 Mar to 31 Mar 2027 is 16 of the 91 days to 14 Jun: 1.10^(75/91) x 1.12^(16/91) = 1.1034904238
    assert eurusd_forward(date(2027, 3, 31)).tolist() == pytest.approx([1.1034904238] * 3, abs=1e-9)
    assert eurusd_forward(date(2027, 3, 15)).tolist() == pytest.approx([1.10] * 3)
    assert eurusd_forward(date(2027, 6, 14)).tolist() == pytest.approx([1.12] * 3)
    with pytest.raises(ValueError):
        eurusd_forward(date(2027, 6, 15))


def test_ttf_leg_is_converted_at_the_eurusd_forward_and_the_ratio_scales_the_short_leg(monkeypatch):
    days = pd.to_datetime(["2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25"])
    closes = {"ONE": pd.Series([30.0] * 4, days), "TWO": pd.Series([3.0] * 4, days)}
    # the futures start on the 23rd and have no close on the 24th: the 20th is dropped, the 24th uses the 23rd
    closes |= fx_futures([1.10, 1.21], [1.12, 1.21], days[[1, 3]])
    spot = pd.Series([1.10, 1.08], days[[0, 3]])  # ECB fixings; the 20th carries forward
    fake_closes(monkeypatch, closes, spot)
    frame = leg_prices(case(ratio=1.15, leg1_in_eur_mwh=True, expiry=date(2027, 3, 31)))
    assert frame.index.tolist() == days[1:].tolist()
    # 30 EUR/MWh x 1.1034904238 USD/EUR / 3.412142 MMBtu/MWh = 9.7020325400 USD/MMBtu
    # 30 x 1.21 = 36.3; / 3.412142 = 10.6384787034
    assert frame.eurusd_forward.tolist() == pytest.approx([1.1034904238, 1.1034904238, 1.21], abs=1e-9)
    assert frame.leg1.tolist() == pytest.approx([9.7020325400, 9.7020325400, 10.6384787034], abs=1e-9)
    # at spot: 30 x 1.10 = 33; / 3.412142 = 9.6713442758, and 30 x 1.08 = 32.4; / 3.412142 = 9.4955016526
    assert frame.leg1_spot_fx.tolist() == pytest.approx([9.6713442758, 9.6713442758, 9.4955016526], abs=1e-9)
    assert frame.leg2.tolist() == pytest.approx([3.45, 3.45, 3.45])  # 1.15 x 3.0
    assert frame.spread.iloc[0] == pytest.approx(6.2520325400, abs=1e-9)


def test_leg_prices_keeps_only_days_both_contracts_traded(monkeypatch):
    fake_closes(monkeypatch, {"ONE": pd.Series([2.0, 2.1, 2.2], DAYS), "TWO": pd.Series([70.0, 72.0], DAYS[[0, 2]])})
    assert leg_prices(case()).index.tolist() == DAYS[[0, 2]].tolist()


def test_the_eurusd_futures_bracket_the_netback_expiry():
    # last trading day: two business days before the third Wednesday (17 Mar and 16 Jun 2027)
    assert EURUSD_FUTURES == (("6EH27.CME", date(2027, 3, 15)), ("6EM27.CME", date(2027, 6, 14)))
    assert date(2027, 3, 17).weekday() == 2 and date(2027, 6, 16).weekday() == 2
    assert 15 <= 17 <= 21 and 15 <= 16 <= 21  # the third Wednesday falls on the 15th to the 21st
    netback = next(c for c in CASES if c.leg1_in_eur_mwh)
    assert EURUSD_FUTURES[0][1] <= netback.expiry <= EURUSD_FUTURES[1][1]


def test_the_three_trades_use_the_units_of_their_contracts():
    flags = {c.key: (c.leg1_per_gallon, c.leg1_in_eur_mwh, c.ratio) for c in CASES}
    assert flags == {
        "distillate_crack": (True, False, 1.0),
        "gasoline_crack": (True, False, 1.0),
        "lng_netback": (False, True, 1.15),
    }


def synthetic_prices(last1: float, last2: float, days: int = 60) -> pd.DataFrame:
    rng = np.random.default_rng(5)
    index = pd.bdate_range(end="2026-11-25", periods=days)
    frame = pd.DataFrame(
        {
            "leg1": last1 * np.exp(np.cumsum(0.01 * rng.standard_normal(days))),
            "leg2": last2 * np.exp(np.cumsum(0.01 * rng.standard_normal(days))),
        },
        index=index,
    )
    frame.iloc[-1] = [last1, last2]
    later = pd.DataFrame({"leg1": [500.0], "leg2": [1.0]}, index=pd.to_datetime(["2026-11-26"]))
    return pd.concat([frame, later])


@pytest.mark.parametrize(
    "last1, last2, step, strike",
    [(139.37, 77.35, 1.0, 62.0), (20.43, 2.85, 0.25, 17.5), (20.48, 2.85, 0.25, 17.75)],
)
def test_inputs_stop_at_the_valuation_date_and_round_the_strike(monkeypatch, last1, last2, step, strike):
    monkeypatch.setattr(rr, "leg_prices", lambda case, refresh: synthetic_prices(last1, last2))
    p = rr.inputs(case(strike_step=step), refresh=False, asof="2026-11-25")
    assert p["asof"] == "2026-11-25"  # the bar of the 26th is ignored
    assert (p["f1"], p["f2"]) == (last1, last2)
    assert p["forward_spread"] == pytest.approx(last1 - last2)
    assert p["strike"] == pytest.approx(strike)
    # 25 Nov 2026 to 30 Apr 2027: 5 + 31 + 31 + 28 + 31 + 30 = 156 days
    assert p["t"] == pytest.approx(156 / 365)
    assert p["df"] == pytest.approx(exp(-0.04 * 156 / 365))


def black76(f: float, strike: float, sd: float) -> tuple[float, float, float]:
    """Undiscounted Black-76 call, with d1 and d2."""
    d1 = (log(f / strike) + 0.5 * sd * sd) / sd
    d2 = d1 - sd
    return f * norm.cdf(d1) - strike * norm.cdf(d2), d1, d2


# zero strike: the spread call is Margrabe's exchange option, a Black-76 call on F1 with
# strike F2 and variance s1^2 + s2^2 - 2 rho s1 s2 = 0.09 + 0.04 - 0.06 = 0.07 a year
MARGRABE = dict(f1=100.0, f2=95.0, strike=0.0, s1=0.3, s2=0.2, rho=0.5, t=0.5, df=0.98)
MARGRABE_SD = sqrt(0.07 * 0.5)


def test_stress_grid_is_the_margrabe_revaluation_at_zero_strike():
    p, volume, sd = MARGRABE, 1000, MARGRABE_SD
    grid = rr.stress_grid(p, case(volume=volume))
    assert len(grid) == 49
    assert sorted(grid.leg1_shock.unique()) == pytest.approx([-0.3, -0.2, -0.1, 0.0, 0.1, 0.2, 0.3])

    a = p["f2"]
    base, d1, d2 = black76(p["f1"], a, sd)
    delta1, delta2 = p["df"] * norm.cdf(d1), -p["df"] * norm.cdf(d2)
    gamma11 = p["df"] * norm.pdf(d1) / (p["f1"] * sd)
    gamma22 = p["df"] * norm.pdf(d2) / (a * sd)
    gamma12 = -p["df"] * norm.pdf(d1) / (a * sd)
    for row in grid.itertuples():
        m1, m2 = p["f1"] * row.leg1_shock, p["f2"] * row.leg2_shock
        full = p["df"] * (black76(p["f1"] + m1, a + m2, sd)[0] - base) * volume
        delta = (delta1 * m1 + delta2 * m2) * volume
        gamma = (0.5 * gamma11 * m1 * m1 + 0.5 * gamma22 * m2 * m2 + gamma12 * m1 * m2) * volume
        assert row.full_revaluation_usd == pytest.approx(full, abs=1e-5)
        assert row.delta_only_usd == pytest.approx(delta, rel=1e-4, abs=1e-5)
        assert row.delta_gamma_usd == pytest.approx(delta + gamma, rel=1e-3, abs=1e-5)

    unshocked = grid[(grid.leg1_shock == 0) & (grid.leg2_shock == 0)].iloc[0]
    assert unshocked.full_revaluation_usd == 0
    # a long call loses most when the long leg falls and the short leg rises, and never more than its premium
    worst = grid.loc[grid.full_revaluation_usd.idxmin()]
    assert (worst.leg1_shock, worst.leg2_shock) == (-0.3, 0.3)
    assert grid.full_revaluation_usd.min() >= -p["df"] * base * volume


def ladder_returns() -> pd.DataFrame:
    """100 days: the long leg moves by -5.0%, -4.9%, ... +4.9%, the short leg not at all."""
    index = pd.bdate_range("2026-01-01", periods=100)
    return pd.DataFrame({"leg1": np.log(1 + (np.arange(100) - 50) / 1000), "leg2": 0.0}, index=index)


def test_historical_var_of_a_linear_position_is_the_interpolated_first_percentile():
    # at expiry and deep in the money the option is F1 - F2 - K: P&L is 1000 x 100 x the long-leg move
    p = dict(f1=100.0, f2=50.0, strike=10.0, s1=0.3, s2=0.2, rho=0.5, t=0.0, df=1.0)
    returns = ladder_returns()
    var = rr.historical_var(p, case(volume=1000), returns)
    # sorted P&L starts -5000, -4900; the 1% quantile of 100 points sits 0.99 of the way between them
    assert var["scenarios"] == 100
    assert var["var_99_full_revaluation_usd"] == pytest.approx(4901.0)
    assert var["var_99_delta_usd"] == pytest.approx(4901.0, rel=1e-6)
    assert var["worst_day"] == returns.index[0].date().isoformat()
    assert var["worst_day_full_revaluation_usd"] == pytest.approx(-5000.0)
    assert var["worst_day_leg_moves"] == pytest.approx([log(0.95), 0.0])


def test_historical_var_of_a_long_option_is_below_its_delta_estimate():
    p = dict(f1=100.0, f2=50.0, strike=50.0, s1=0.3, s2=0.2, rho=0.5, t=0.5, df=0.98)
    var = rr.historical_var(p, case(volume=1000), ladder_returns())
    assert 0 < var["var_99_full_revaluation_usd"] < var["var_99_delta_usd"]


def test_spot_conversion_is_a_margrabe_reprice_at_the_spot_converted_forward():
    p, sd, a = MARGRABE | {"fx": {"leg1_spot_fx": 99.0}}, MARGRABE_SD, MARGRABE["f2"]
    out = rr.spot_conversion(p, case(volume=1000, leg1_in_eur_mwh=True))
    assert out["f1_change"] == pytest.approx(1.0)
    assert out["f1_change_pct"] == pytest.approx(1.0101010101, abs=1e-9)  # 100 / 99 - 1
    at_spot = p["df"] * black76(99.0, a, sd)[0]
    change = p["df"] * black76(100.0, a, sd)[0] - at_spot
    assert out["price_at_spot"] == pytest.approx(at_spot, abs=1e-7)
    assert out["price_change"] == pytest.approx(change, abs=1e-7)
    assert out["price_change_pct"] == pytest.approx(100 * change / at_spot, abs=1e-5)
    assert out["premium_change_usd"] == pytest.approx(change * 1000, abs=1e-4)
