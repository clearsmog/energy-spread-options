"""Public market data and the statistics the pricers need.

Prices are daily closes of single futures contracts (one delivery month, no
roll) from Yahoo Finance, fetched at run time into ``data/raw`` (not
committed: Yahoo's terms do not allow redistribution). EUR/USD futures come
the same way; EUR/USD spot is the ECB euro reference rate. The repo commits
derived statistics only.

Volatilities and correlations here are historical, from daily log returns.
Nothing in this module is an implied volatility.
"""

from __future__ import annotations

import io
import zipfile
from math import atanh, sqrt, tanh
from pathlib import Path

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"

MWH_PER_MMBTU = 1 / 3.412142  # 1 MWh = 3.412142 MMBtu
GALLONS_PER_BARREL = 42
ECB_ZIP = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
TRADING_DAYS = 252


def contract_close(ticker: str, refresh: bool = False) -> pd.Series:
    """Daily close of one futures contract, e.g. ``CLM27.NYM``."""
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / f"{ticker}.csv"
    if path.exists() and not refresh:
        s = pd.read_csv(path, index_col=0, parse_dates=True)["close"]
    else:
        import yfinance as yf

        hist = yf.Ticker(ticker).history(period="max", auto_adjust=False)
        s = hist["Close"].dropna()
        if s.empty:
            raise RuntimeError(f"no data for {ticker}")
        s.index = s.index.tz_localize(None).normalize()
        s.rename("close").to_csv(path)
    s.index.name = "date"
    return s.rename(ticker)


def ecb_eurusd(refresh: bool = False) -> pd.Series:
    """USD per EUR, ECB euro foreign exchange reference rate."""
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / "ecb_eurusd.csv"
    if path.exists() and not refresh:
        return pd.read_csv(path, index_col=0, parse_dates=True)["USD"]
    payload = requests.get(ECB_ZIP, timeout=60).content
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        frame = pd.read_csv(z.open("eurofxref-hist.csv"), usecols=["Date", "USD"], parse_dates=["Date"])
    s = frame.dropna().set_index("Date")["USD"].sort_index()
    s.to_csv(path)
    return s


def annualised_vol(returns: pd.Series) -> float:
    return float(returns.std(ddof=1) * sqrt(TRADING_DAYS))


def correlation_interval(rho: float, n_obs: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a correlation from the Fisher transformation."""
    half = z / sqrt(n_obs - 3)
    return tanh(atanh(rho) - half), tanh(atanh(rho) + half)


def vol_interval(vol: float, n_obs: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a volatility; standard error is vol / sqrt(2 (n - 1)) for normal returns."""
    se = vol / sqrt(2 * (n_obs - 1))
    return vol - z * se, vol + z * se


def multi_day_correlation(returns: pd.DataFrame, k: int) -> tuple[float, float]:
    """Correlation of overlapping k-day log returns, and its standard error.

    Overlapping windows use every start day, so the estimate does not depend
    on where the blocks begin. They are not independent: the standard error
    (1 - rho^2) / sqrt(n / k - 1) counts n / k independent k-day returns.
    """
    sums = returns.rolling(k).sum().dropna()
    rho = float(sums.leg1.corr(sums.leg2))
    return rho, (1 - rho * rho) / sqrt(len(returns) / k - 1)


def vol_by_block(leg1: pd.Series, leg2: pd.Series, block: int, blocks: int) -> list[dict]:
    """Annualised vols of both legs in consecutive ``block``-day periods, oldest first."""
    prices = pd.concat([leg1.rename("leg1"), leg2.rename("leg2")], axis=1).dropna()
    returns = np.log(prices).diff().dropna().tail(block * blocks)
    start = len(returns) % block
    out = []
    for i in range(start, len(returns), block):
        part = returns.iloc[i : i + block]
        out.append(
            {
                "from": part.index[0].date().isoformat(),
                "to": part.index[-1].date().isoformat(),
                "vol1": annualised_vol(part.leg1),
                "vol2": annualised_vol(part.leg2),
            }
        )
    return out


def pair_statistics(leg1: pd.Series, leg2: pd.Series, window: int) -> dict:
    """Vols and correlation of two price series over the last ``window`` common days."""
    prices = pd.concat([leg1.rename("leg1"), leg2.rename("leg2")], axis=1).dropna()
    returns = np.log(prices).diff().dropna().tail(window)
    n_obs = len(returns)
    rho = float(returns.leg1.corr(returns.leg2))
    vol1, vol2 = annualised_vol(returns.leg1), annualised_vol(returns.leg2)
    out = {
        "window_days": n_obs,
        "from": returns.index[0].date().isoformat(),
        "to": returns.index[-1].date().isoformat(),
        "vol1": vol1,
        "vol2": vol2,
        "vol1_interval": vol_interval(vol1, n_obs),
        "vol2_interval": vol_interval(vol2, n_obs),
        "rho": rho,
        "rho_interval": correlation_interval(rho, n_obs),
    }
    out["rho_se"] = multi_day_correlation(returns, 1)[1]
    for k in (5, 10):
        out[f"rho_{k}d"], out[f"rho_{k}d_se"] = multi_day_correlation(returns, k)
    # a close that is hours stale shows up as correlation with the other leg's next or previous day
    out["rho_leg1_lags_leg2"] = float(returns.leg1.corr(returns.leg2.shift(1)))
    out["rho_leg1_leads_leg2"] = float(returns.leg1.shift(1).corr(returns.leg2))
    out["rho_lead_lag_se"] = 1 / sqrt(n_obs - 1)
    return out
