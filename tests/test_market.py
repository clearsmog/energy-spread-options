"""Statistics on synthetic return series."""

from math import sqrt

import numpy as np
import pandas as pd
import pytest

from energy_spread_options.market import multi_day_correlation, pair_statistics, vol_by_block


def prices(rho=0.6, days=2000, vol1=0.3, vol2=0.2, seed=3):
    rng = np.random.default_rng(seed)
    z1 = rng.standard_normal(days)
    z2 = rho * z1 + sqrt(1 - rho * rho) * rng.standard_normal(days)
    index = pd.bdate_range("2019-01-01", periods=days)
    leg1 = pd.Series(50 * np.exp(np.cumsum(vol1 / sqrt(252) * z1)), index=index)
    leg2 = pd.Series(40 * np.exp(np.cumsum(vol2 / sqrt(252) * z2)), index=index)
    return leg1, leg2


def test_multi_day_correlation_recovers_a_constant_correlation_within_its_standard_error():
    leg1, leg2 = prices()
    returns = pd.DataFrame({"leg1": np.log(leg1).diff(), "leg2": np.log(leg2).diff()}).dropna()
    daily, daily_se = multi_day_correlation(returns, 1)
    assert daily == pytest.approx(returns.leg1.corr(returns.leg2))
    assert daily_se == pytest.approx((1 - daily**2) / sqrt(len(returns) - 1))
    for k in (5, 10):
        rho, se = multi_day_correlation(returns, k)
        assert abs(rho - 0.6) < 3 * se
        assert se > daily_se


def test_pair_statistics_finds_no_lead_lag_in_synchronous_series():
    stats = pair_statistics(*prices(), window=1500)
    assert stats["rho"] == pytest.approx(0.6, abs=0.05)
    assert stats["vol1"] == pytest.approx(0.3, rel=0.1)
    assert abs(stats["rho_leg1_lags_leg2"]) < 3 * stats["rho_lead_lag_se"]
    assert abs(stats["rho_leg1_leads_leg2"]) < 3 * stats["rho_lead_lag_se"]


def test_vol_by_block_splits_the_tail_into_equal_periods():
    leg1, leg2 = prices()
    blocks = vol_by_block(leg1, leg2, 125, 6)
    assert len(blocks) == 6
    assert blocks[-1]["to"] == leg1.index[-1].date().isoformat()
    assert blocks[0]["to"] < blocks[1]["from"]
    assert all(b["vol1"] == pytest.approx(0.3, rel=0.25) for b in blocks)
