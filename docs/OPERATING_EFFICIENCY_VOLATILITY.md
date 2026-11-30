# Operating Efficiency and Volatility Budgeting

Version 1.1.0 of `operating_efficiency_volatility` is available for Research backtests, allocation reviews and Paper Settings. It decides after each exchange week's final close and uses the next regular open for execution. A backtest also decides after the first requested session closes.

Paper preparation uses reconciled holdings. When required inputs are unavailable and there are no usable targets, preparation stops before building orders. A verified decision that all issuers fail the profitability screen can still target cash. Version 1.1.0 requires its own explicit paper approval after saving settings. [Paper approvals and preparation](PAPER_TRADING.md#approvals-and-rebalance-timing)

## Eligibility and signals

The modeled universe uses the selected snapshot and its membership rules. Each stock needs 253 timely daily sessions matching SPY and positive share volume on at least ten of the latest 20 sessions. The latest comparable original SEC 10-Q or 10-K must precede the decision date by at most 150 calendar days and supply positive periodic net income, positive balance-sheet assets, nonnegative cash and two positive comparable revenue values.

Revenue must use the same reporting definition, accession and comparable period basis. Reported consolidated revenue precedes contract-revenue tags. The component fallbacks require both goods and services revenue or both net interest income and noninterest income in each period. The signal audit identifies the concept used. Missing or conflicting evidence can reduce eligibility.

The model selects the top 70 issuers by 63-session median daily dollar volume, using the most liquid eligible share class per issuer. The composite combines two sets of equal-weighted ranks.

- **Fundamentals, 60%.** Within-sector ranks of annualized revenue divided by fiscal-end total assets, cash divided by total assets, and symmetric year-over-year revenue growth. Symmetric growth divides the current-minus-prior difference by the larger revenue. A singleton sector receives a neutral rank. Asset turnover uses total assets so the separate cash signal captures cash intensity.
- **Technicals, 40%.** Ranks across the 70-issuer pool of negative 63-to-252-session volatility ratio, 63-session Kaufman efficiency and 63-session intraday minus dividend-adjusted overnight log returns. The Kaufman ratio measures how directional the path is in either direction.

## Selection and sizing

The model selects up to 25 stocks and five per sector using forecast `0.25 × (composite − 0.5)`, an incumbent bonus of `0.04`, and squared 126-session residuals relative to `0.98 × SPY` with risk aversion 2. It then applies the stock cap, sector cap and minimum cash reserve to weights proportional to:

`(63-session median dollar volume / $1B)^0.30 × (1 + 0.5 × fundamental rank) / (63-session stock volatility / 0.015)^0.25`

After sizing, the model estimates portfolio volatility from the 63 daily portfolio returns implied by the target weights and constituent total returns. If the estimate exceeds SPY's over the same window, it scales down the weights together and holds the difference in cash. It preserves a retained stock's reference weight within 25 basis points of the target when doing so fits the position, sector, cash and volatility limits. Backtests reference the decision close and size simulated fills at the next open. Paper uses reconciled quantities and the latest close. Price gaps and subsequent moves can change realized weights, costs and volatility.

## Historical comparisons

Both comparisons use the same saved S&P 500 snapshot `e4e8e404174a4b277f729c75`, $100,000 starting capital, Higher costs, Strict coverage and ex-date dividends. The later dates had already been evaluated on 1.0.0. The 1.1.0 replay measures the revision on those dates.

| Window | v1.0.0 net return | v1.1.0 net return | SPY net return | v1.1.0 annualized volatility | SPY annualized volatility |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2017–2023 | +256.43% | +202.13% | +136.18% | 18.62% | 18.68% |
| 2024–Nov 27, 2026 | +72.57% | +55.26% | +59.62% | 15.73% | 16.10% |

| Calendar year | v1.1.0 net return | SPY net return | Lead |
| --- | ---: | ---: | ---: |
| 2017 | +25.37% | +20.41% | +4.95 pp |
| 2018 | -2.77% | -4.95% | +2.18 pp |
| 2019 | +30.63% | +31.13% | -0.51 pp |
| 2020 | +36.39% | +18.49% | +17.90 pp |
| 2021 | +28.03% | +28.62% | -0.59 pp |
| 2022 | -15.28% | -18.17% | +2.90 pp |
| 2023 | +28.26% | +26.19% | +2.07 pp |
| 2024 | +26.59% | +25.98% | +0.62 pp |
| 2025 | +18.13% | +17.72% | +0.41 pp |
| 2026 through Nov 27 | +3.82% | +7.64% | -3.82 pp |

Version 1.1.0 cleared the original development threshold of +2 percentage points above SPY in five of seven years. It lagged SPY cumulatively in the later window by 4.37 points. Average stock exposure was 88.39% in development and 90.77% in the later window. Estimated target volatility stayed within the SPY budget on all 517 modeled decisions.

In the later window gross traded dollars per year were 4.59× average NAV, down from 4.81× in the saved v1.0.0 result. Turning off the 25-basis-point band in isolation raised the v1.1.0 estimate to 5.03× and modeled costs from $2,900 to $3,189. The band dampens changes at decision time. Next-open sizing can still create small fills.

Historical membership and some sector labels are retrospective. Filing coverage measures available inputs under the revenue rule. It does not establish that each tag choice matches the full original statement. [Research and execution assumptions](RESEARCH_CONTRACT.md)
