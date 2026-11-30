# Operating Efficiency and Volatility Budgeting

Operating Efficiency and Volatility Budgeting (`operating_efficiency_volatility` v1.0.0) is available for Research backtests, allocation reviews, and Paper Settings. It decides after each exchange week's final close and executes at the next regular open (plus an initial decision after a backtest's first session closes).

In Paper Settings, select the strategy and save your universe and policy, then record explicit matching strategy/version approval. Switching from another active strategy preserves held positions, uses reconciled holdings as incumbents during preparation, and cannot be saved until any active or broker-staged paper plan finishes reconciling at the broker. [Paper approvals and preparation](PAPER_TRADING.md#approvals-and-rebalance-timing)

## Eligibility and signals

Stocks must be covered S&P 500 members on the decision date with 253 timely daily sessions (matching SPY) and at least ten sessions with positive share volume in the latest 20 sessions. Each issuer's latest comparable original SEC `10-Q` or `10-K` filing (`filed < decision_date`, no more than 150 calendar days old) must report:

- Positive periodic net income.
- Positive unambiguous balance-sheet `Assets` and non-negative balance-sheet `Cash` across standard US-GAAP cash tags (`CashAndCashEquivalentsAtCarryingValue`, `CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents`, `Cash`, `CashAndCashEquivalentsAtCarryingValueIncludingDiscontinuedOperations`, `CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsIncludingDisposalGroupAndDiscontinuedOperations`, `CashAndDueFromBanks`, and `CashCashEquivalentsAndShortTermInvestments`).
- Positive current- and prior-period comparable SEC `Revenue` (`REVENUE_TAGS`, with fallbacks for `SalesRevenueGoodsNet + SalesRevenueServicesNet` and `InterestAndDividendIncomeOperating + NoninterestIncome`).

Among qualifying stocks, the model keeps the most liquid share class per SEC CIK by 63-session median daily dollar volume and selects the top 70 issuers (`LIQUID_POOL = 70`). Within that pool it computes cross-sectional ordinal percentile ranks across two pillars:

- **Operating fundamental efficiency (60%):**
  1. Net Operating Asset Turnover (`NOAT`): annualized revenue divided by `max(Assets - Cash, 0.10 * Assets)`.
  2. Internal liquidity cushion (`Cash / Assets`).
  3. Symmetric YoY revenue growth: `(revenue - prior_revenue) / max(revenue, prior_revenue)`.
- **Microstructure and accumulation quality (40%):**
  1. Short- vs long-horizon volatility compression: `-(vol_63 / vol_252)`.
  2. 63-session Kaufman Efficiency Ratio (`KER_63`): `|sum(r_63)| / sum(|r_63|)`.
  3. 63-session daytime minus overnight accumulation: cumulative intraday log return minus cumulative overnight dividend-adjusted log return.

## Selection and sizing

Using `forecast = 0.25 * (composite - 0.5)`, greedy portfolio construction selects up to 25 stocks maximizing expected utility net of residual tracking error to SPY over the last 126 sessions (`risk_aversion = 2`, `beta = 0.98`), with an incumbent hysteresis bonus of `0.04` to curb weekly turnover and at most five holdings per sector. Before Aperture's standard portfolio caps (5% stock max, 25% sector max, 2% cash reserve), pre-cap weights scale by:

`(dv_63 / $1B)^0.30 * (1 + 0.5 * fund_rank) / (vol_63 / 0.015)^0.25`

## 2017–2023 Higher-cost development backtest (2024+ held out)

January 3, 2017 through December 29, 2023 on snapshot `929bc41021fc36750e4e776ad8bccdf712547500a081a297e41cec0790c6f5a7`, `$100,000` initial capital, Higher costs (`15 bps` base slippage per side + `1 bp` fee + size slippage), Strict coverage, and ex-date dividends (`2024+` strictly reserved as an untouched holdout):

| Metric | Strategy | SPY |
| --- | ---: | ---: |
| Cumulative net return | +256.43% | +136.18% |
| Ending equity | $356,432.44 | $236,184.73 |
| Annualized net return (CAGR) | 19.96% | |
| Maximum drawdown | −27.99% | |
| Total trading costs | $10,537.17 | $161.92 |

| Calendar year | Strategy | SPY | Lead |
| --- | ---: | ---: | ---: |
| 2017 | +27.47% | +20.41% | +7.05 pp |
| 2018 | +2.09% | −4.95% | +7.04 pp |
| 2019 | +35.06% | +31.13% | +3.93 pp |
| 2020 | +34.37% | +18.49% | +15.88 pp |
| 2021 | +34.15% | +28.62% | +5.53 pp |
| 2022 | −15.91% | −18.17% | +2.26 pp |
| 2023 | +33.79% | +26.19% | +7.60 pp |

Operating balance-sheet and revenue factors resolved for 164,713 of 167,418 positive periodic-income stock-weeks (98.38% overall; 98.09%–100.00% inside the Top-70 liquid pool across 2017–2023). At 20 bps base slippage plus liquidity costs over the same 2017–2023 window, all seven years remained at least +2.07 percentage points above SPY (+250.34% cumulative). On the subsequent out-of-sample validation window (January 2, 2024 through November 27, 2026 on updated snapshot `e4e8e404174a`, Higher costs, Strict, ex-date), the strategy returned +72.57% (20.69% CAGR, 17.52% volatility, −19.33% max drawdown) versus +59.62% for SPY (+2.07 pp in 2024, +7.69 pp in 2025, −0.16 pp YTD through November 27, 2026). Selecting the strategy in Paper Settings requires explicit user approval of the matching configuration before any paper orders can be staged. [Research and execution assumptions](RESEARCH_CONTRACT.md)
