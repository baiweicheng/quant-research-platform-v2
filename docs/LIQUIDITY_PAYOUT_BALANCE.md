# Liquidity and Payout Balance

Liquidity and Payout Balance v1.0.0 is available in **Research → Strategy library**. It combines the stock targets from Liquidity and Volatility Rotation v1.0.0 and Payout Stability v1.0.0 in equal proportions. The liquidity basket follows sustained participation and uses a rebound rule during broad market declines. The payout basket favors profitable issuers with consistent cash distributions. Combining them can reduce swings relative to SPY when the two signals favor different stocks. [Liquidity rules](LIQUIDITY_VOLATILITY_ROTATION.md) · [Payout rules](PAYOUT_STABILITY.md)

## Portfolio rules

The strategy makes its first backtest decision after the first trading session’s close and then decides after the final exchange session each week. Each sleeve uses its own previous targets to apply its existing holding preference. Each supplies up to 25 stock targets. The combined portfolio invests in at most one listing per issuer. When both sleeves select different classes of the same issuer, the combined target goes to the class with the larger proposed weight. The final targets cap issuer weight at 5% and sector weight at 25%, and reserve at least 2% in cash. Existing weights within 15 basis points of their target can carry forward if those limits permit. One combined portfolio trades at the next regular session’s open. Each release must keep the two published sleeve rules or explicitly version a change.

## Development results

The three forward windows ran from July 2, 2020 through December 29, 2023. Each started from $100,000 cash in the same frozen snapshot with Strict coverage, ex-date dividend reinvestment and Higher costs for both portfolios. Chained annualized net return was **18.11% vs 13.38% for SPY**. The relative wealth ratio’s largest peak-to-trough decline was **4.47%**. Annualized daily volatility was 17.22% vs 17.37% for SPY. The strategy’s maximum absolute drawdown was 21.75% vs 24.50% for SPY.

| Forward window | Annualized lead vs. SPY |
| --- | ---: |
| July 2020–August 2021 | +0.14 pp |
| August 2021–October 2022 | +6.40 pp |
| October 2022–December 2023 | +6.34 pp |

The strategy led in 531 of 626 overlapping 252-session intervals. Tracking error was 4.01% and the daily information ratio was 1.02. The continuous 2017–2023 replay led SPY by 3.68 annualized points and trailed it in 2017, 2018 and 2019. One 2017 corporate-action sale lacked observed trailing dollar volume. Every scored or required stress fill had observed trailing dollar volume.

The lead was +3.46 annualized points with double modeled trading costs, +4.42 points when executing one additional session later and +2.16 points without NVIDIA and Broadcom, its top two contributing issuers. All six parameter neighbors had a positive lead. The component and portfolio rules use previously explored data. The three forward windows provide internal development evidence.

## User validation

The registered historical comparison is **January 2, 2024 through November 27, 2026** on S&P 500 snapshot `e4e8e404174a4b277f729c75`, saved November 29, 2026 at 8:05 p.m. Eastern. Use **Research → Validation**, select this strategy and snapshot, and enter January 3, 2017 as the development start. The strategy’s Validation recipe fixes $100,000 from the UI, Higher costs, Strict coverage and ex-date total-return accounting. The historical success rule requires a positive end-to-end net SPY lead and no more than 10% drawdown in the strategy-to-SPY wealth ratio. The result displays this drawdown beside average allocation. Distributions, daily prices and annual returns remain subject to the documented source and execution conventions. The user already examined the reserved calendar dates for constituent strategies. The historical comparison on this blend remains user-owned and the independent prospective horizon is 12 months. [Validation workflow](RESEARCH_VALIDATION.md) · [Research assumptions](RESEARCH_CONTRACT.md)
