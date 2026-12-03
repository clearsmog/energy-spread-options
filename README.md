# Energy spread options: pricing, model review and risk

A spread option pays on the difference between two prices. Refining margins, LNG
netbacks, storage and transport capacity are all spread options, so they sit inside most
structured energy deals. This repo implements six pricers, reviews the standard desk formula
(Kirk's approximation) against an exact benchmark, and runs the risk numbers on three
transactions built from public futures prices:

1. **Distillate crack** – NY Harbor ULSD less WTI, June 2027 futures, call.
2. **Gasoline crack** – RBOB less WTI, June 2027 futures, call.
3. **US LNG netback** – TTF less 1.15 × Henry Hub, May 2027 futures, call.

Personal build, public data only, invented deal terms. Built with AI coding agents
(Claude Code). 108 pytest tests. The Kirk functions also ship as an Excel VBA module.

## Results at a glance

| Question | Answer |
|---|---|
| Is the benchmark right? | The one-dimensional integral matches QuantLib's integration engine to **1e-7** and Monte Carlo to within **1 standard error** on all three trades |
| Is Kirk good enough at the money? | Yes. Error is **0.01%**, **0.06%** and **0.0006%** of the price on the three trades |
| Where does Kirk fail? | Out of the money at high correlation. On the distillate crack the error is **+4.0%** at a strike 1.25 × the forward spread, **+15%** at 1.5 × and **+72%** at 2 ×. Bjerksund-Stensland is **0.3%** low at 1.25 × and **1.4%** low at 1.5 × |
| What does Kirk do to correlation? | Exact prices at one flat correlation of 0.883 read back through Kirk as **0.876 to 0.940** across strikes: a skew that is not in the model |
| What matters more than the formula? | The inputs. The 95% sampling interval of the long-leg volatility moves the price by **±13%**, **±16%** and **±9%**; one or two years of history changes it by **20%**, **15%** and **24%** |
| What is the LNG netback option, in risk terms? | A TTF option. Henry Hub × 1.15 is 14% of the TTF price, so correlation and Henry Hub volatility move the price by under **1%** |
| Does delta-gamma work for stress? | No. On the crack options a ±10% move in each leg leaves delta-gamma up to **USD 0.6m** and **USD 1.7m** away from full revaluation, on premiums of USD 2.8m and 1.4m |
| A common mistake | The short-leg delta is not −N(d2) when the strike is not zero. On the distillate crack the textbook form gives −0.472, Kirk's full delta −0.489 and the exact integral −0.494: the textbook form leaves out **3.6%** of Kirk's own crude hedge and **4.5%** of the exact one |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/strike-ladder-dark.svg">
  <img alt="Kirk's price error by strike for the three trades on a log scale, and the correlation Kirk implies from exact prices for the two crack spreads" src="docs/img/strike-ladder-light.svg">
</picture>

**Contents:** [Model](#model) · [Data and inputs](#data-and-inputs) · [1. Pricers and their checks](#1-pricers-and-their-checks) · [2. Where Kirk fails](#2-where-kirk-fails) · [3. The three trades](#3-the-three-trades) · [4. Input risk against formula risk](#4-input-risk-against-formula-risk) · [5. Greeks, stress and VaR](#5-greeks-stress-and-var) · [VBA](#vba) · [Limitations](#limitations) · [Run](#run) · [References](#references)

## Model

Call payoff at expiry T: max(F1 − h × F2 − K, 0). F1 and F2 are futures prices, h a ratio,
K the strike. Under the pricing measure each future is a driftless geometric Brownian
motion, dFi / Fi = σi dWi, and the two Wiener processes have correlation ρ. Vols and
correlation are constant. The ratio needs no extra work: h × F2 is lognormal with the same
volatility, so every pricer takes h × F2 as its second future.

| Pricer | What it is |
|---|---|
| Margrabe | Exact for K = 0 (an exchange option) |
| Kirk | Treats F2 + K as one lognormal with volatility σ2 × F2 / (F2 + K), then applies Margrabe. Exact at K = 0, undefined when F2 + K ≤ 0 |
| Bjerksund-Stensland | The exact value of the fixed exercise rule Kirk's formula implies, so never above the exact price. Far out of the money at high correlation it turns negative (section 2) |
| Exact integral | Given F2(T), F1(T) is lognormal, so the inner expectation is a Black formula. One Gaussian integral remains, done by adaptive quadrature. The benchmark |
| Bachelier | Normal model on the spread with absolute vols σi × Fi. A different model, shown for comparison |
| Monte Carlo | Terminal simulation with antithetic draws and the K = 0 payoff as control variate. A second check on the integral |

## Data and inputs

| Series | Source | Use |
|---|---|---|
| Single-contract daily closes: `HOM27.NYM`, `RBM27.NYM`, `CLM27.NYM`, `TTFK27.NYM`, `NGK27.NYM` | Yahoo Finance, fetched at run time into `data/raw` (not committed: Yahoo's terms do not allow redistribution) | Forward prices, vols, correlation |
| EUR/USD futures daily closes: `6EH27.CME`, `6EM27.CME` | Yahoo Finance, same path | EUR/USD forward for the netback expiry: TTF from EUR/MWh to USD/MMBtu (1 MWh = 3.412142 MMBtu) |
| EUR/USD spot | [ECB euro reference rates](https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip) | Comparison with the forward only |

Each series is one delivery month, so there is no roll in the returns. Products are
converted from USD/gallon at 42 gallons a barrel. Valuation date 25 November 2026.
Volatilities and correlation are **historical**, from the last 250 daily log returns of
those same contracts. No free source of implied volatility for these options was found.

TTF is converted at the EUR/USD forward for the option's expiry, which makes the long leg
the USD forward price of TTF. The forward is read from the CME EUR/USD futures either side
of 31 March 2027: March 2027 (last trading day 15 March, 1.1034 on the valuation date) and
June 2027 (14 June, 1.1078), interpolated in the log by calendar days to **1.1041**. The
two futures put USD rates 1.6 points a year above EUR rates. The ECB spot fixing that day
was 1.0935, so the forward is 0.97% above it. The rate gap accounts for 0.57% of that. The
rest is the move in EUR/USD between the ECB fixing at 14:15 CET and the futures close.

| Trade | Long leg | Short leg | Forward spread | Strike | Expiry | Vols | Correlation | Volume |
|---|---|---|---|---|---|---|---|---|
| Distillate crack | 139.37 | 77.35 | 62.02 USD/bbl | 62.00 | 30 Apr 2027 | 26.7% / 25.3% | 0.883 | 500,000 bbl |
| Gasoline crack | 110.36 | 77.35 | 33.01 USD/bbl | 33.00 | 30 Apr 2027 | 24.5% / 25.3% | 0.936 | 500,000 bbl |
| LNG netback | 20.63 | 2.85 (1.15 × 2.48) | 17.78 USD/MMBtu | 17.75 | 31 Mar 2027 | 50.0% / 17.1% | 0.234 | 3,400,000 MMBtu |

Each trade is a European option on the spread of two futures of one delivery month: June
2027 for the cracks, May 2027 for the netback. It expires on the date in the table, before
the futures do, and pays on that day's futures prices. Strikes are the forward spread
rounded: at the money, for illustration. The 1.15 ratio follows the published pricing
formula of US LNG sale-and-purchase agreements (115% of Henry Hub plus a fixed fee). A
real netback strike would be that fee plus shipping and regasification, far below the
forward spread, so the real option is deep in the money. Discounting uses a flat 4% rate,
an assumption.

## 1. Pricers and their checks

| Check | Result |
|---|---|
| Kirk against QuantLib `KirkEngine` | agree to 1e-10 on 5 parameter sets, calls and puts |
| Bjerksund-Stensland against QuantLib `BjerksundStenslandSpreadEngine` | agree to 1e-10 |
| Exact integral against QuantLib `PearsonSpreadEngine` | agree to 1e-7 |
| Monte Carlo (400,000 antithetic pairs) against the exact integral | −0.2, +0.4 and −0.7 standard errors on the three trades |
| Limit cases | K = 0 gives Margrabe; zero short-leg vol gives Black-76 with strike F2 + K; zero time gives intrinsic value |
| Identities | put-call parity; call(F1, F2, K) = put(F2, F1, −K); prices scale with (F1, F2, K); the price falls as correlation or strike rises |
| Domain | F2 + K ≤ 0 raises an error in Kirk and is priced by the integral; ρ = 1 is handled |

The control variate cuts Monte Carlo variance by **6.6 ×**, **3.7 ×** and **18 ×** on the
three trades. It works best where the strike is small against the option's volatility.

## 2. Where Kirk fails

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/error-map-dark.svg">
  <img alt="Heatmaps of the price error of Kirk's approximation and of the Bjerksund-Stensland formula by strike and correlation, for out-of-the-money one-year calls" src="docs/img/error-map-light.svg">
</picture>

The maps use oil-like vols (30% and 28%), one year to expiry, and calls 22% out of the
money. Up to a correlation of 0.7 Kirk stays within **2.4%** and Bjerksund-Stensland within
**0.6%**. Above it Kirk overprices more and more; Bjerksund-Stensland errs the other way
and by far less.

In the two hatched cells the Bjerksund-Stensland price is negative. The formula values a
fixed exercise rule, and that rule also exercises on paths where the payoff is negative.
Far out of the money at high correlation those paths outweigh the rest. The exact prices
in those cells are close to zero. The pricer does not floor the result: it follows the
published formula and matches QuantLib there too, and a test pins the case.

The full grid has 576 options: three maturities, in, at and out of the money. Both formulas
are exact at K = 0. On the 504 options with a non-zero strike, Kirk is within 1% of the
exact price on **79%** and Bjerksund-Stensland on **88%**. Bjerksund-Stensland is negative
on 7 of them.

Three more findings:

- **Negative strikes.** Used directly at K = −0.5 × F2, Kirk is **3.4%** low at one year
  and **9.4%** low at three (ρ = 0.3). Swapping the legs with
  call(F1, F2, K) = put(F2, F1, −K), so that the strike always joins a leg with a positive
  sign, cuts that to **0.4%** and **1.1%**.
- **Implied correlation.** A correlation backed out through Kirk at one strike is wrong at
  another. With a true flat ρ of 0.90 the Kirk-implied value runs from 0.898 to 0.944
  across strikes, and at a far strike no correlation in (−1, 1) matches the price.
- **Short-leg delta.** Kirk's volatility depends on F2, so the delta to the short leg has
  a second term that many write-ups omit. `greeks.py` has the full form, tested against
  bumps.

## 3. The three trades

Price per unit and error against the exact integral:

| Trade | Exact | Premium | Kirk | Bjerksund-Stensland | Bachelier |
|---|---|---|---|---|---|
| Distillate crack | 5.627 USD/bbl | USD 2.81m | +0.013% | −0.051% | +0.07% |
| Gasoline crack | 2.858 USD/bbl | USD 1.43m | −0.059% | −0.109% | −0.03% |
| LNG netback | 2.366 USD/MMBtu | USD 8.05m | +0.0006% | −0.0004% | +0.43% |

At the money, any of the formulas would do. Kirk's error by strike on the distillate crack:

| Strike / forward spread | 0.5 | 0.75 | 1.0 | 1.1 | 1.25 | 1.5 | 2.0 |
|---|---|---|---|---|---|---|---|
| Kirk | −0.005% | −0.19% | +0.01% | +0.84% | +4.0% | +14.8% | +72% |
| Bjerksund-Stensland | −0.001% | −0.02% | −0.05% | −0.09% | −0.27% | −1.4% | −21% |
| Kirk-implied correlation (true 0.883) | 0.876 | 0.876 | 0.883 | 0.886 | 0.894 | 0.907 | 0.940 |

The LNG netback never leaves 0.1% at any strike. Its short leg is 14% of the long leg
and the correlation is low, so Kirk's lognormal shortcut costs nothing.

**Review conclusion.** Kirk is acceptable for at-the-money and in-the-money crack options
and for the netback structure at every strike tested. For crack options struck more than
10% above the forward spread, Bjerksund-Stensland holds to about 1.25 × (0.3% and 0.5% low
on the two cracks). Beyond that use the integral: at 1.5 × Bjerksund-Stensland is 1.4% and
3.8% low, at 2 × 21% and 71%. Never carry a Kirk-implied correlation from one strike to
another.

## 4. Input risk against formula risk

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/parameter-risk-dark.svg">
  <img alt="Bar chart on a log scale comparing Kirk's approximation error with the price range from the sampling error of correlation and of long-leg volatility, for the three trades" src="docs/img/parameter-risk-light.svg">
</picture>

Half-width of the price range from the 95% sampling interval of each input (250 days,
normal returns assumed, so the true intervals are wider), as a share of the price:

| Trade | Kirk's error | Correlation | Long-leg vol | Short-leg vol | 2 years of history instead of 1 |
|---|---|---|---|---|---|
| Distillate crack | 0.013% | 4.2% (0.85 to 0.91) | 13.4% | 4.7% | −19.5% |
| Gasoline crack | 0.059% | 6.7% (0.92 to 0.95) | 16.5% | 7.8% | −14.5% |
| LNG netback | 0.0006% | 0.6% (0.11 to 0.35) | 8.7% | 0.1% | −23.5% |

The choice of window moves the price more than anything else, because one-year vols sit
well above two-year vols. Two effects are mixed in that gap. 2026 was a volatile year, and
a fixed contract gets more volatile as it nears expiry (the Samuelson effect): the
two-year window reaches back to when these contracts were two and a half years from
expiry. Annualised vol of each contract by half-year:

| Half-year to | ULSD | RBOB | WTI | TTF | Henry Hub |
|---|---|---|---|---|---|
| 31 May 2024 | 13.8% | 15.0% | 11.3% | 19.1% | 15.9% |
| 27 Nov 2024 | 17.4% | 18.8% | 16.0% | 15.6% | 12.7% |
| 30 May 2025 | 15.7% | 17.1% | 16.4% | 23.0% | 15.5% |
| 26 Nov 2025 | 16.5% | 15.5% | 15.1% | 15.5% | 9.6% |
| 29 May 2026 | 25.8% | 23.6% | 24.6% | 56.3% | 17.0% |
| 25 Nov 2026 | 27.6% | 25.4% | 26.1% | 43.0% | 17.3% |

Vols show no trend over the first four half-years and step up in the last two. That points
to the calendar more than to maturity, but one contract cannot separate the two, and the
option's life covers shorter maturities than any day in the sample.

Asynchronous closes are a second input question for the netback, since TTF and Henry Hub
trade in different time zones. This sample shows no sign of it. The correlation is 0.23 on
daily returns (standard error 0.06), 0.21 on overlapping 5-day returns (0.14) and 0.22 on
overlapping 10-day returns (0.19). The correlation of TTF with Henry Hub's move one day
earlier is +0.06 and with its move one day later −0.10 (0.06). None of these differences
is significant, and the price barely reacts to correlation, which is the point of the
next section.

Converting TTF at the EUR/USD forward folds the exchange rate into the long leg. Its vol
is 50.5% in EUR/MWh and 50.0% in USD/MMBtu; the forward's vol is 5.3% with a correlation
of −0.15 to TTF. The currency effect is about half a vol point.

## 5. Greeks, stress and VaR

Greeks for a long position, from bumps of the exact integral. Deltas are per unit; vegas
and the correlation sensitivity are for the whole position:

| Greek | Distillate crack | Gasoline crack | LNG netback |
|---|---|---|---|
| Delta, long leg | +0.517 | +0.509 | +0.552 |
| Delta, short leg | −0.494 | −0.494 | −0.445 |
| Vega, long leg, per vol point | USD 162k | USD 110k | USD 160k |
| Vega, short leg, per vol point | −USD 59k | −USD 50k | −USD 4k |
| Correlation, per 0.01 | −USD 43k | −USD 61k | −USD 4k |
| Cross-gamma | negative | negative | negative |

A spread option is short correlation, for calls and puts alike: when the legs move
together the spread moves less. The short-leg vega is negative on all three trades,
because a more volatile short leg that is positively correlated with the long leg can
narrow the spread's volatility.

**Stress.** Full revaluation of the distillate crack under joint price shocks, USD m:

| ULSD \ WTI | −20% | −10% | 0 | +10% | +20% |
|---|---|---|---|---|---|
| +20% | +18.5 | +14.7 | +11.0 | +7.5 | +4.3 |
| +10% | +11.7 | +8.1 | +4.8 | +1.9 | −0.2 |
| 0 | +5.3 | +2.3 | 0 | −1.5 | −2.3 |
| −10% | +0.2 | −1.4 | −2.3 | −2.7 | −2.8 |
| −20% | −2.3 | −2.7 | −2.8 | −2.8 | −2.8 |

Along the diagonal, where both legs move by the same percentage, the P&L stays between
−2.3 and +4.3. The large numbers are where the legs part, which a correlation of 0.88 makes rare and a supply shock makes
real. Inside ±10% a delta-gamma estimate with the cross-gamma term is already up to
USD 0.6m from full revaluation (gasoline: USD 1.7m), so stress and VaR on these
positions need full revaluation.

**One-day 99% VaR**, historical simulation over the last 500 joint daily moves, full
revaluation:

| Trade | VaR, full revaluation | VaR, delta only | Worst day | Loss that day |
|---|---|---|---|---|
| Distillate crack | USD 0.65m | USD 0.70m | 23 Mar 2026 | USD 1.13m |
| Gasoline crack | USD 0.43m | USD 0.47m | 2 Nov 2026 | USD 0.60m |
| LNG netback | USD 2.08m | USD 2.24m | 10 Mar 2026 | USD 3.60m |

Delta-only VaR overstates the loss of a long option by 7% to 9%: it ignores the gamma
the holder owns. For a short position the sign flips and delta-only understates it.

## VBA

`vba/SpreadOptions.bas` has `KirkSpread`, `KirkSpreadVol`, `KirkDelta1`, `KirkDelta2`,
`KirkCorrSens` and `MargrabeSpread` as worksheet functions. Checked in Excel for Mac
16.115.3 against `tests/vba_vectors.csv` (8 cases, calls and puts, price and three
sensitivities, 32 values): largest difference from the Python values **4.9e-13**.

With zero spread volatility or T = 0, `KirkSpread` returns the intrinsic value, as `kirk`
does, and the three sensitivity functions return `#NUM!`, where `kirk_greeks` raises an
error. In the same Excel check, the first test case with both vols at zero and again with
T = 0 gave 0.018677, which is 0.983 × (139.369 − 77.35 − 62), and `#NUM!` three times.

## Limitations

- Lognormal legs with constant volatility: no smile, no jumps, no term structure of
  volatility. Real implied correlations skew for those reasons as well.
- Historical vols and correlation, not implied ones. Section 4 shows how much that matters.
- European exercise on futures prices at one date. Options settled on monthly average
  prices and multi-month strips are not covered.
- The EUR/USD forward is interpolated between two futures prices, which assumes a constant
  interest-rate gap between their last trading days, and the futures closes are not taken
  at the same time as the TTF close. The forward of TTF paid in USD is the TTF futures
  price times the EUR/USD forward, with no covariance term. Against conversion
  at the ECB spot fixing, the forward raises the TTF leg by 0.97% (0.20 USD/MMBtu) and the
  netback premium by 4.8% (USD 0.37m) at the same strike. The crack spreads are in USD on
  both legs.
- The flat 4% discount rate is an assumption. Deal terms are invented.
- VaR holds vols, correlation and time fixed and uses 500 days. The older scenarios are
  moves of the same contracts further from expiry and in a calmer period (section 4), so
  they are smaller than moves at today's maturity.
- Yahoo closes are not exchange settlement files. `TTFK27.NYM` is the NYMEX-listed TTF
  contract.

## Run

```bash
uv sync
uv run pytest                              # 108 tests, needs QuantLib (dev dependency)
uv run python scripts/run_review.py --refresh --asof 2026-11-25   # fetch prices, write output/
uv run python scripts/figures.py           # docs/img/*.svg
uv run python scripts/vba_vectors.py       # tests/vba_vectors.csv
```

| Path | Content |
|---|---|
| `src/energy_spread_options/pricing.py` | the six pricers |
| `src/energy_spread_options/greeks.py` | closed-form Kirk Greeks, bumped Greeks for any pricer |
| `src/energy_spread_options/review.py` | error grids, Kirk-implied correlation |
| `src/energy_spread_options/market.py`, `cases.py` | data, statistics, the three trades |
| `output/` | every number in this README: `summary.json` and the CSV tables |

## References

- Margrabe, W. (1978). The value of an option to exchange one asset for another. *Journal of Finance* 33(1), 177-186. doi:10.1111/j.1540-6261.1978.tb03397.x
- Kirk, E. (1995). Correlation in the energy markets. In *Managing Energy Price Risk*, Risk Publications and Enron. Not indexed by Crossref; cited as in QuantLib's `kirkengine.hpp`.
- Bjerksund, P. and Stensland, G. (2014). Closed form spread option valuation. *Quantitative Finance* 14(10), 1785-1794. doi:10.1080/14697688.2011.617775. The formula here follows QuantLib's implementation.
- Carmona, R. and Durrleman, V. (2003). Pricing and hedging spread options. *SIAM Review* 45(4), 627-685. doi:10.1137/S0036144503424798
- Pearson, N. D. (1995). An efficient approach for pricing spread options. *Journal of Derivatives* 3(1), 76-91. doi:10.3905/jod.1995.407928
- Li, M., Deng, S.-J. and Zhou, J. (2008). Closed-form approximations for spread option prices and Greeks. *Journal of Derivatives* 15(3), 58-80. doi:10.3905/jod.2008.702506
- Alòs, E. and León, J. A. (2016). On the short-maturity behaviour of the implied volatility skew for random strike options and applications to option pricing approximation. *Quantitative Finance* 16(1), 31-42. doi:10.1080/14697688.2015.1013499
