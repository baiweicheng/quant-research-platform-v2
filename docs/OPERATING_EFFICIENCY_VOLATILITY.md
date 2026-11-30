# Operating Efficiency and Volatility Budgeting

Version 1.3.0 of `operating_efficiency_volatility` is available for Research backtests, allocation reviews and Paper Settings. It decides after each exchange week's final close and uses the next regular open for execution. A backtest also decides after the first requested session closes.

Paper preparation uses reconciled holdings. When required inputs are unavailable and there are no usable targets, preparation stops before building orders. A verified decision that all issuers fail the profitability screen can still target cash. Version 1.3.0 requires its own explicit paper approval after saving settings. [Paper approvals and preparation](PAPER_TRADING.md#approvals-and-rebalance-timing)

## Eligibility and signals

The modeled universe uses the selected snapshot and its membership rules. Each stock needs 253 timely daily sessions matching SPY and positive share volume on at least ten of the latest 20 sessions. The latest comparable original SEC 10-Q or 10-K must precede the decision date by at most 150 calendar days and supply positive periodic net income, positive balance-sheet assets, nonnegative cash and two positive comparable revenue values.

Revenue must use the same reporting definition, accession and comparable period basis. Reported consolidated revenue precedes contract-revenue tags. The component fallbacks require both goods and services revenue or both net interest income and noninterest income in each period. The signal audit identifies the concept used. Missing or conflicting evidence can reduce eligibility.

The model selects the top 70 issuers by 63-session median daily dollar volume, using the most liquid eligible share class per issuer. The composite combines two sets of equal-weighted ranks.

- **Fundamentals, 60%.** Ranks across the 70-issuer pool of annualized revenue divided by fiscal-end total assets, cash divided by total assets, and symmetric year-over-year revenue growth. Symmetric growth divides the current-minus-prior difference by the larger revenue. Asset turnover uses total assets so the separate cash signal captures cash intensity.
- **Technicals, 40%.** Ranks across the 70-issuer pool of negative 63-to-252-session volatility ratio, 63-session Kaufman efficiency and 63-session intraday minus dividend-adjusted overnight log returns. The Kaufman ratio measures how directional the path is in either direction.

## Selection and sizing

The model selects up to 25 stocks and five per sector using forecast `0.25 × (composite − 0.5)`, an incumbent bonus of `0.04`, and squared 126-session residuals relative to `0.98 × SPY` with risk aversion 2. It then applies the stock cap, sector cap and minimum cash reserve to weights proportional to:

`(63-session median dollar volume / $1B)^0.30 × (1 + 0.5 × fundamental rank) / (63-session stock volatility / 0.015)^0.25`

A stock's 63-session volatility adjusts its relative position size. SPY continues to inform selection through the 126-session residuals. Portfolio exposure follows the position, sector and cash limits and can have higher realized volatility than SPY. The model preserves a retained stock's reference weight within 25 basis points of its target when it fits those limits. Backtests reference the decision close and size simulated fills at the next open. Paper uses reconciled quantities and the latest close. Price gaps and subsequent moves can change realized weights, costs and volatility.

## Historical comparisons

The v1.3.0 Higher-cost, Strict-coverage backtest on snapshot `e4e8e404174a4b277f729c75` ran continuously from January 3, 2017 through November 27, 2026. It returned **+503.69%** net versus **+273.74%** for SPY. Every decision records a sector for each selected stock. The annual sector counts group positive target positions by the calendar year of the decision.

### Earlier versions

The replays use the same saved S&P 500 snapshot `e4e8e404174a4b277f729c75`, $100,000 starting capital, Higher costs, Strict coverage and ex-date dividends. The 2024–2026 dates had already been evaluated on earlier versions.

| Window | v1.0.0 net return | v1.1.0 net return | v1.2.0 net return | SPY net return | v1.2.0 annualized volatility | SPY annualized volatility |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2017–2023 | +256.43% | +202.13% | +228.00% | +136.18% | 19.92% | 18.68% |
| 2024–Nov 27, 2026 | +72.57% | +55.26% | +55.86% | +59.62% | 16.73% | 16.10% |

| Calendar year | v1.2.0 net return | SPY net return | Lead |
| --- | ---: | ---: | ---: |
| 2017 | +30.11% | +20.41% | +9.69 pp |
| 2018 | -2.89% | -4.95% | +2.06 pp |
| 2019 | +34.31% | +31.13% | +3.18 pp |
| 2020 | +35.57% | +18.49% | +17.08 pp |
| 2021 | +32.66% | +28.62% | +4.05 pp |
| 2022 | -17.50% | -18.17% | +0.67 pp |
| 2023 | +30.26% | +26.19% | +4.07 pp |
| 2024 | +27.50% | +25.98% | +1.53 pp |
| 2025 | +17.32% | +17.72% | -0.40 pp |
| 2026 through Nov 27 | +4.20% | +7.64% | -3.44 pp |

Version 1.2.0 cleared the original development threshold of +2 percentage points above SPY in six of seven years. The 2022 lead was 0.67 points. It lagged SPY cumulatively in the later window by 3.76 points. Average stock exposure was 96.81% in development and 96.75% in the later window.

In the later window, gross traded dollars averaged 4.66× NAV annually with $2,956 in modeled costs. The 25-basis-point band dampens changes at decision time. Next-open sizing can still create small fills.

Historical membership and some sector labels are retrospective. Filing coverage measures available inputs under the revenue rule. [Research and execution assumptions](RESEARCH_CONTRACT.md)
