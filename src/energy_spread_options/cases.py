"""The transactions the review is run on.

All terms are invented for illustration. The structures are standard:

* a crack spread option: a refined product future less a crude future, per
  barrel. NYMEX lists crack spread options on these pairs.
* a US LNG netback option: TTF less 1.15 x Henry Hub less a strike. 115% of
  Henry Hub plus a fixed fee is the published pricing formula of US LNG
  sale-and-purchase agreements. In a real deal the strike would be the fee
  plus shipping and regasification, a few USD/MMBtu, which puts the option
  deep in the money.

Each is a European option on the spread of two futures of one delivery
month, with one expiry before the futures expire, paying on the futures
prices of that day. The strike is the forward spread rounded to
``strike_step``: at the money, for illustration.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from .market import GALLONS_PER_BARREL, MWH_PER_MMBTU, contract_close, ecb_eurusd


@dataclass(frozen=True)
class Case:
    key: str
    name: str
    leg1: str  # long leg label
    leg2: str  # short leg label
    ticker1: str
    ticker2: str
    ratio: float  # h in F1 - h * F2 - K
    unit: str
    strike_step: float  # at-the-money strike is the forward spread rounded to this
    volume: float  # units of leg 1
    expiry: date
    kind: str = "call"
    leg1_in_eur_mwh: bool = False
    leg1_per_gallon: bool = False


CASES = [
    Case(
        key="distillate_crack",
        name="Distillate crack spread call, June 2027",
        leg1="NY Harbor ULSD",
        leg2="WTI crude",
        ticker1="HOM27.NYM",
        ticker2="CLM27.NYM",
        ratio=1.0,
        unit="USD/bbl",
        strike_step=1.0,
        volume=500_000,
        expiry=date(2027, 4, 30),
        leg1_per_gallon=True,
    ),
    Case(
        key="gasoline_crack",
        name="Gasoline crack spread call, June 2027",
        leg1="RBOB gasoline",
        leg2="WTI crude",
        ticker1="RBM27.NYM",
        ticker2="CLM27.NYM",
        ratio=1.0,
        unit="USD/bbl",
        strike_step=1.0,
        volume=500_000,
        expiry=date(2027, 4, 30),
        leg1_per_gallon=True,
    ),
    Case(
        key="lng_netback",
        name="US LNG netback call, TTF less 1.15 x Henry Hub, May 2027",
        leg1="Dutch TTF",
        leg2="Henry Hub",
        ticker1="TTFK27.NYM",
        ticker2="NGK27.NYM",
        ratio=1.15,
        unit="USD/MMBtu",
        strike_step=0.25,
        volume=3_400_000,
        expiry=date(2027, 3, 31),
        leg1_in_eur_mwh=True,
    ),
]


def leg_prices(case: Case, refresh: bool = False) -> pd.DataFrame:
    """Both legs in the case's unit on common trading days.

    ``leg2`` already includes the ratio, so the spread is leg1 - leg2.
    TTF is converted from EUR/MWh at the ECB reference rate of the day (the
    previous fixing on days without one).
    """
    one = contract_close(case.ticker1, refresh)
    two = contract_close(case.ticker2, refresh)
    frame = pd.concat([one.rename("leg1_native"), two.rename("leg2_native")], axis=1).dropna()
    frame["leg1"] = frame.leg1_native
    if case.leg1_per_gallon:
        frame["leg1"] = frame.leg1_native * GALLONS_PER_BARREL
    if case.leg1_in_eur_mwh:
        fx = ecb_eurusd(refresh).reindex(frame.index, method="ffill")
        frame["eurusd"] = fx
        frame["leg1"] = frame.leg1_native * fx * MWH_PER_MMBTU
    frame["leg2"] = frame.leg2_native * case.ratio
    frame["spread"] = frame.leg1 - frame.leg2
    return frame
