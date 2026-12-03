"""Run the model review on the three transactions and write ``output/``.

    uv run python scripts/run_review.py            # cached prices if present
    uv run python scripts/run_review.py --refresh  # fetch prices again

Writes CSV tables and ``output/summary.json``. Raw prices stay in
``data/raw`` (not committed).
"""

from __future__ import annotations

import argparse
import json
from math import exp, log
from pathlib import Path

import numpy as np
import pandas as pd

from energy_spread_options.cases import CASES, EURUSD_FUTURES, Case, leg_prices
from energy_spread_options.greeks import bump_greeks, kirk_greeks
from energy_spread_options.market import annualised_vol, contract_close, pair_statistics, vol_by_block
from energy_spread_options.pricing import (
    bachelier,
    bjerksund_stensland,
    exact,
    kirk,
    kirk_swapped,
    monte_carlo,
)
from energy_spread_options.review import error_grid, implied_correlation_skew, kirk_implied_correlation

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
WINDOW = 250  # trading days behind the base vols and correlation
DISCOUNT_RATE = 0.04  # flat, continuously compounded: an assumption, not a market curve
PRICE_SHOCKS = [-0.30, -0.20, -0.10, 0.0, 0.10, 0.20, 0.30]


def inputs(case: Case, refresh: bool, asof: str | None) -> dict:
    prices = leg_prices(case, refresh)
    # the current day's bar is not a settlement yet: stop at the last full day
    cutoff = pd.Timestamp(asof) if asof else pd.Timestamp.today().normalize() - pd.Timedelta(days=1)
    prices = prices[prices.index <= cutoff]
    last = prices.iloc[-1]
    asof = prices.index[-1].date()
    t = (case.expiry - asof).days / 365
    stats = pair_statistics(prices.leg1, prices.leg2, WINDOW)
    long_stats = pair_statistics(prices.leg1, prices.leg2, 2 * WINDOW)
    forward_spread = float(last.leg1 - last.leg2)
    strike = round(forward_spread / case.strike_step) * case.strike_step
    out = {
        "asof": asof.isoformat(),
        "expiry": case.expiry.isoformat(),
        "t": t,
        "df": exp(-DISCOUNT_RATE * t),
        "f1": float(last.leg1),
        "f2": float(last.leg2),
        "forward_spread": forward_spread,
        "strike": float(strike),
        "s1": stats["vol1"],
        "s2": stats["vol2"],
        "rho": stats["rho"],
        "stats_1y": stats,
        "stats_2y": long_stats,
        "vol_by_half_year": vol_by_block(prices.leg1, prices.leg2, WINDOW // 2, 6),
        "history_days": int(len(prices)),
        "_returns": np.log(prices[["leg1", "leg2"]]).diff().dropna().tail(2 * WINDOW),
    }
    if case.leg1_in_eur_mwh:
        native = np.log(prices.leg1_native).diff().dropna().tail(WINDOW)
        fx = np.log(prices.eurusd_forward).diff().dropna().tail(WINDOW)
        (near, near_day), (far, far_day) = EURUSD_FUTURES
        near_price, far_price = (float(contract_close(x)[:cutoff].iloc[-1]) for x in (near, far))
        # continuously compounded USD rate less EUR rate between the two futures
        gap = log(far_price / near_price) / ((far_day - near_day).days / 365)
        out["fx"] = {
            "eurusd_forward": float(last.eurusd_forward),
            "eurusd_spot": float(last.eurusd_spot),
            "futures": {near: near_price, far: far_price},
            "futures_last_trading_days": {near: near_day.isoformat(), far: far_day.isoformat()},
            "rate_gap_between_futures": gap,
            # what that gap alone adds from today to expiry; the rest of forward / spot is the
            # move in EUR/USD between the ECB fixing (14:15 CET) and the futures close
            "forward_premium_pct_at_that_gap": 100 * (exp(gap * t) - 1),
            "forward_over_ecb_spot_pct": 100 * (float(last.eurusd_forward) / float(last.eurusd_spot) - 1),
            "leg1_spot_fx": float(last.leg1_spot_fx),
            "vol_leg1_spot_fx": annualised_vol(np.log(prices.leg1_spot_fx).diff().dropna().tail(WINDOW)),
            "leg1_native": float(last.leg1_native),
            "vol_leg1_eur": annualised_vol(native),
            "vol_leg1_usd": stats["vol1"],
            "vol_eurusd": annualised_vol(fx),
            "rho_leg1_eurusd": float(native.corr(fx)),
        }
    return out


def model_prices(p: dict, kind: str) -> dict:
    a = (p["f1"], p["f2"], p["strike"], p["s1"], p["s2"], p["rho"], p["t"], p["df"], kind)
    ref = exact(*a)
    mc = monte_carlo(*a, paths=400_000, seed=7)
    g = kirk_greeks(*a)
    out = {
        "exact": ref,
        "kirk": kirk(*a),
        "bjerksund_stensland": bjerksund_stensland(*a),
        "bachelier": bachelier(*a),
        "monte_carlo": mc.price,
        "monte_carlo_stderr": mc.stderr,
        "monte_carlo_plain_stderr": mc.plain_stderr,
        "monte_carlo_variance_ratio": mc.variance_ratio,
        "monte_carlo_gap_in_stderr": (mc.price - ref) / mc.stderr,
        "kirk_spread_vol": g["spread_vol"],
        "kirk_delta2": g["delta2"],
        "kirk_delta2_naive": g["delta2_naive"],
    }
    for name in ("kirk", "bjerksund_stensland", "bachelier"):
        out[f"{name}_error"] = out[name] - ref
        out[f"{name}_error_pct"] = 100 * (out[name] - ref) / ref
    return out


def greeks_table(p: dict, case: Case) -> pd.DataFrame:
    a = (p["f1"], p["f2"], p["strike"], p["s1"], p["s2"], p["rho"], p["t"], p["df"], case.kind)
    ex = bump_greeks(*a).as_dict()
    kk = kirk_greeks(*a)
    rows = []
    for name in ("price", "delta1", "delta2", "gamma11", "gamma22", "gamma12", "vega1", "vega2", "corr"):
        rows.append(
            {
                "greek": name,
                "exact": ex[name],
                "kirk_closed_form": kk.get(name, np.nan),
                "exact_position_usd": ex[name] * case.volume,
            }
        )
    rows.append({"greek": "delta2_naive", "exact": np.nan, "kirk_closed_form": kk["delta2_naive"]})
    return pd.DataFrame(rows)


def parameter_risk(p: dict, case: Case, prices: dict) -> dict:
    """Price moves from the sampling error of the inputs, next to Kirk's error."""

    def px(s1=p["s1"], s2=p["s2"], rho=p["rho"]):
        return exact(p["f1"], p["f2"], p["strike"], s1, s2, rho, p["t"], p["df"], case.kind)

    st = p["stats_1y"]
    rho_lo, rho_hi = st["rho_interval"]
    v1_lo, v1_hi = st["vol1_interval"]
    v2_lo, v2_hi = st["vol2_interval"]
    base = prices["exact"]
    two_year = px(p["stats_2y"]["vol1"], p["stats_2y"]["vol2"], p["stats_2y"]["rho"])
    out = {
        "kirk_error": prices["kirk_error"],
        "rho_interval": (rho_lo, rho_hi),
        "price_at_rho_low": px(rho=rho_lo),
        "price_at_rho_high": px(rho=rho_hi),
        "price_at_vol1_low": px(s1=v1_lo),
        "price_at_vol1_high": px(s1=v1_hi),
        "price_at_vol2_low": px(s2=v2_lo),
        "price_at_vol2_high": px(s2=v2_hi),
        "price_with_2y_inputs": two_year,
        "price_at_rho_5d": px(rho=st["rho_5d"]),
    }
    out["rho_half_range"] = (out["price_at_rho_low"] - out["price_at_rho_high"]) / 2
    out["vol1_half_range"] = (out["price_at_vol1_high"] - out["price_at_vol1_low"]) / 2
    out["vol2_half_range"] = abs(out["price_at_vol2_high"] - out["price_at_vol2_low"]) / 2
    out["window_change"] = two_year - base
    biggest = max(out["rho_half_range"], out["vol1_half_range"], out["vol2_half_range"])
    out["largest_input_half_range"] = biggest
    out["input_error_over_kirk_error"] = biggest / abs(prices["kirk_error"]) if prices["kirk_error"] else float("inf")
    return out


def strike_ladder(p: dict, case: Case) -> pd.DataFrame:
    """Kirk's error and Kirk-implied correlation from in to out of the money."""
    step = p["forward_spread"]
    rows = []
    for mult in (0.5, 0.75, 0.9, 1.0, 1.1, 1.25, 1.5, 2.0):
        k = round(mult * step / case.strike_step) * case.strike_step
        a = (p["f1"], p["f2"], k, p["s1"], p["s2"], p["rho"], p["t"], p["df"])
        ref = exact(*a)
        kk = kirk(*a)
        bs = bjerksund_stensland(*a)
        vega_rho = abs(bump_greeks(*a).corr)
        rows.append(
            {
                "strike": k,
                "strike_over_forward_spread": mult,
                "exact": ref,
                "kirk": kk,
                "kirk_error": kk - ref,
                "kirk_error_pct": 100 * (kk - ref) / ref,
                "bjerksund_stensland_error_pct": 100 * (bs - ref) / ref,
                "kirk_implied_rho": kirk_implied_correlation(ref, a[0], a[1], k, *a[3:5], a[6], a[7]),
                "kirk_error_in_corr_points": (kk - ref) / vega_rho if vega_rho > 0 else np.nan,
            }
        )
    return pd.DataFrame(rows)


def stress_grid(p: dict, case: Case) -> pd.DataFrame:
    """Full revaluation of a long position under joint price shocks, in USD.

    Compared with the delta-gamma estimate from the base Greeks, including
    the cross-gamma term.
    """
    a = (p["strike"], p["s1"], p["s2"], p["rho"], p["t"], p["df"], case.kind)
    g = bump_greeks(p["f1"], p["f2"], *a)
    rows = []
    for x in PRICE_SHOCKS:
        for y in PRICE_SHOCKS:
            d1, d2 = p["f1"] * x, p["f2"] * y
            full = exact(p["f1"] + d1, p["f2"] + d2, *a) - g.price
            dg = (
                g.delta1 * d1
                + g.delta2 * d2
                + 0.5 * g.gamma11 * d1 * d1
                + 0.5 * g.gamma22 * d2 * d2
                + g.gamma12 * d1 * d2
            )
            rows.append(
                {
                    "leg1_shock": x,
                    "leg2_shock": y,
                    "full_revaluation_usd": full * case.volume,
                    "delta_gamma_usd": dg * case.volume,
                    "delta_only_usd": (g.delta1 * d1 + g.delta2 * d2) * case.volume,
                }
            )
    return pd.DataFrame(rows)


def historical_var(p: dict, case: Case, returns: pd.DataFrame) -> dict:
    """One-day 99% historical-simulation VaR of a long position, in USD.

    Each of the last 500 joint daily moves of the two futures is applied to
    today's prices and the option is revalued in full. Vols, correlation and
    time are held fixed. The delta estimate uses the base deltas only.
    """
    a = (p["strike"], p["s1"], p["s2"], p["rho"], p["t"], p["df"], case.kind)
    g = bump_greeks(p["f1"], p["f2"], *a)
    full, delta = [], []
    for r1, r2 in returns.itertuples(index=False):
        n1, n2 = p["f1"] * exp(r1), p["f2"] * exp(r2)
        full.append(exact(n1, n2, *a) - g.price)
        delta.append(g.delta1 * (n1 - p["f1"]) + g.delta2 * (n2 - p["f2"]))
    full = np.array(full) * case.volume
    delta = np.array(delta) * case.volume
    worst = int(full.argmin())
    return {
        "scenarios": int(len(full)),
        "var_99_full_revaluation_usd": float(-np.quantile(full, 0.01)),
        "var_99_delta_usd": float(-np.quantile(delta, 0.01)),
        "worst_day": returns.index[worst].date().isoformat(),
        "worst_day_full_revaluation_usd": float(full[worst]),
        "worst_day_delta_usd": float(delta[worst]),
        "worst_day_leg_moves": [float(returns.iloc[worst, 0]), float(returns.iloc[worst, 1])],
    }


def spot_conversion(p: dict, case: Case) -> dict:
    """What converting the EUR leg at spot EUR/USD instead of the forward would change.

    The forward of a EUR futures price paid in USD at expiry is the futures
    price times the EUR/USD forward: the drift EUR/USD has under the USD
    measure is the interest-rate gap, and the covariance terms of the two
    factors cancel. The strike and the other inputs are held.
    """
    a = (p["strike"], p["s1"], p["s2"], p["rho"], p["t"], p["df"], case.kind)
    f1_spot = p["fx"]["leg1_spot_fx"]
    base = exact(p["f1"], p["f2"], *a)
    at_spot = exact(f1_spot, p["f2"], *a)
    return {
        "f1_at_spot": f1_spot,
        "f1_change": p["f1"] - f1_spot,
        "f1_change_pct": 100 * (p["f1"] / f1_spot - 1),
        "price_at_spot": at_spot,
        "price_change": base - at_spot,
        "price_change_pct": 100 * (base - at_spot) / at_spot,
        "premium_change_usd": (base - at_spot) * case.volume,
    }


def correlation_stress(p: dict, case: Case) -> pd.DataFrame:
    rows = []
    for rho in (0.0, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99):
        a = (p["f1"], p["f2"], p["strike"], p["s1"], p["s2"], rho, p["t"], p["df"], case.kind)
        ref = exact(*a)
        rows.append(
            {
                "rho": rho,
                "exact": ref,
                "kirk_error_pct": 100 * (kirk(*a) - ref) / ref,
                "position_usd": ref * case.volume,
            }
        )
    return pd.DataFrame(rows)


def generic_review() -> dict:
    """Error maps on a unit grid, independent of any market data."""
    strikes = [0.0, 0.1, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0]
    rhos = [0.0, 0.3, 0.5, 0.7, 0.8, 0.9, 0.95, 0.99]
    frames = []
    for label, m in (("at_the_money", 0.0), ("out_of_the_money", -0.25), ("in_the_money", 0.25)):
        for t in (0.25, 1.0, 3.0):
            grid = error_grid(10.0, 0.30, 0.28, t, strikes, rhos, moneyness=m)
            grid["region"] = label
            frames.append(grid)
    grid = pd.concat(frames, ignore_index=True)
    grid.to_csv(OUT / "error_grid_oil_vols.csv", index=False)

    negative = []
    for rho in (0.3, 0.9):
        for t in (1.0, 3.0):
            a = (5.0, 10.0, -5.0, 0.6, 0.5, rho, t)
            ref = exact(*a)
            negative.append(
                {
                    "rho": rho,
                    "t": t,
                    "exact": ref,
                    "kirk_direct_pct": 100 * (kirk(*a) - ref) / ref,
                    "kirk_swapped_pct": 100 * (kirk_swapped(*a) - ref) / ref,
                }
            )
    pd.DataFrame(negative).to_csv(OUT / "negative_strike.csv", index=False)

    skew = implied_correlation_skew(14.0, 10.0, 0.6, 0.5, 0.9, 1.0, [-3.0, 0.0, 2.0, 5.0, 10.0, 20.0])
    skew.to_csv(OUT / "kirk_implied_correlation_generic.csv", index=False)

    one_year = grid[grid.t == 1.0]
    atm = one_year[one_year.region == "at_the_money"]
    otm = one_year[one_year.region == "out_of_the_money"]
    struck = grid[grid.k_over_f2 > 0]  # both formulas are exact at K = 0
    otm_low_rho = otm[otm.rho <= 0.7]
    return {
        "grid_rows": int(len(grid)),
        "grid_rows_nonzero_strike": int(len(struck)),
        "share_of_nonzero_strike_kirk_within_1pct": float((struck.kirk_rel.abs() <= 0.01).mean()),
        "share_of_nonzero_strike_bjst_within_1pct": float((struck.bjerksund_stensland_rel.abs() <= 0.01).mean()),
        "max_abs_kirk_error_pct_otm_1y_rho_up_to_0.7": float(100 * otm_low_rho.kirk_rel.abs().max()),
        "max_abs_bjst_error_pct_otm_1y_rho_up_to_0.7": float(100 * otm_low_rho.bjerksund_stensland_rel.abs().max()),
        "negative_bjst_prices_in_grid": int((grid.bjerksund_stensland < 0).sum()),
        "negative_bjst_prices_otm_1y": int((otm.bjerksund_stensland < 0).sum()),
        "max_abs_kirk_error_pct_atm_1y": float(100 * atm.kirk_rel.abs().max()),
        "max_abs_kirk_error_pct_otm_1y": float(100 * otm.kirk_rel.abs().max()),
        "max_abs_bjst_error_pct_otm_1y": float(100 * otm.bjerksund_stensland_rel.abs().max()),
        "share_of_grid_kirk_within_1pct": float((grid.kirk_rel.abs() <= 0.01).mean()),
        "share_of_grid_bjst_within_1pct": float((grid.bjerksund_stensland_rel.abs() <= 0.01).mean()),
    }


def convergence(p: dict, case: Case) -> pd.DataFrame:
    a = (p["f1"], p["f2"], p["strike"], p["s1"], p["s2"], p["rho"], p["t"], p["df"], case.kind)
    ref = exact(*a)
    rows = []
    for paths in (1_000, 4_000, 16_000, 64_000, 256_000, 1_024_000):
        mc = monte_carlo(*a, paths=paths, seed=7)
        rows.append(
            {
                "paths": paths,
                "price": mc.price,
                "stderr": mc.stderr,
                "error": mc.price - ref,
                "plain_price": mc.plain_price,
                "plain_stderr": mc.plain_stderr,
                "plain_error": mc.plain_price - ref,
            }
        )
    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="fetch prices again")
    parser.add_argument("--asof", help="valuation date, YYYY-MM-DD (default: yesterday)")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)

    summary = {"window_days": WINDOW, "discount_rate": DISCOUNT_RATE, "cases": {}}
    for case in CASES:
        p = inputs(case, args.refresh, args.asof)
        returns = p.pop("_returns")
        prices = model_prices(p, case.kind)
        greeks = greeks_table(p, case)
        ladder = strike_ladder(p, case)
        stress = stress_grid(p, case)
        greeks.to_csv(OUT / f"{case.key}_greeks.csv", index=False)
        ladder.to_csv(OUT / f"{case.key}_strike_ladder.csv", index=False)
        stress.to_csv(OUT / f"{case.key}_stress.csv", index=False)
        correlation_stress(p, case).to_csv(OUT / f"{case.key}_correlation_stress.csv", index=False)
        convergence(p, case).to_csv(OUT / f"{case.key}_mc_convergence.csv", index=False)
        worst = stress.assign(gap=(stress.delta_gamma_usd - stress.full_revaluation_usd).abs())
        summary["cases"][case.key] = {
            "name": case.name,
            "unit": case.unit,
            "volume": case.volume,
            "ratio": case.ratio,
            "kind": case.kind,
            "tickers": [case.ticker1, case.ticker2],
            "inputs": p,
            "prices": prices,
            "premium_usd": prices["exact"] * case.volume,
            "parameter_risk": parameter_risk(p, case, prices),
            "historical_var": historical_var(p, case, returns),
            "stress": {
                "worst_full_revaluation_usd": float(stress.full_revaluation_usd.min()),
                "best_full_revaluation_usd": float(stress.full_revaluation_usd.max()),
                "largest_delta_gamma_gap_usd": float(worst.gap.max()),
                "largest_delta_only_gap_usd": float(
                    (stress.delta_only_usd - stress.full_revaluation_usd).abs().max()
                ),
            },
        }
        if case.leg1_in_eur_mwh:
            summary["cases"][case.key]["spot_conversion"] = spot_conversion(p, case)
    summary["generic"] = generic_review()
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2, default=float) + "\n")

    for key, c in summary["cases"].items():
        i, pr, par = c["inputs"], c["prices"], c["parameter_risk"]
        print(f"\n{c['name']}  as of {i['asof']}, expiry {i['expiry']} (T = {i['t']:.3f})")
        print(f"  F1 {i['f1']:.3f}  F2 {i['f2']:.3f}  K {i['strike']:.2f}  vols {i['s1']:.3f} / {i['s2']:.3f}  rho {i['rho']:.3f}")
        print(
            f"  exact {pr['exact']:.4f}  Kirk {pr['kirk_error_pct']:+.3f}%  Bj-St {pr['bjerksund_stensland_error_pct']:+.3f}%"
            f"  Bachelier {pr['bachelier_error_pct']:+.2f}%  MC gap {pr['monte_carlo_gap_in_stderr']:+.2f} s.e."
        )
        print(
            f"  input half-ranges: rho {par['rho_half_range']:.4f}, vol1 {par['vol1_half_range']:.4f}, vol2 {par['vol2_half_range']:.4f}"
            f"  = {par['input_error_over_kirk_error']:.0f} x Kirk's error"
        )
    print("\ngeneric:", json.dumps(summary["generic"], indent=2))


if __name__ == "__main__":
    main()
