"""Public market data and the statistics the pricers need.

Prices are daily closes of single futures contracts (one delivery month, no
roll) from Yahoo Finance, fetched at run time into ``data/raw`` (not
committed: Yahoo's terms do not allow redistribution). EUR/USD is the ECB
euro reference rate. The repo commits derived statistics only.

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


def non_overlapping(returns: pd.DataFrame, k: int) -> pd.DataFrame:
    """k-day log returns in non-overlapping blocks counted back from the last day."""
    m = len(returns) // k * k
    tail = returns.iloc[len(returns) - m :]
    return tail.groupby(np.arange(m) // k).sum()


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
    for k in (5, 10):
        blocks = non_overlapping(returns, k)
        out[f"rho_{k}d"] = float(blocks.leg1.corr(blocks.leg2))
        out[f"n_{k}d"] = len(blocks)
    return out
