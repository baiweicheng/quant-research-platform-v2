# Earnings-Weighted Diversification v1.1.0

Earnings-Weighted Diversification is a weekly, long-only US equity strategy available in Aperture Research and Paper Settings. It allocates 35% of its target budget to an earnings-weighted stock basket and 32.5% each to the existing Liquidity and Volatility Rotation and Payout Stability rules.

## Weekly decisions

- Screen the decision-date S&P 500 roster for positive comparable income in an original SEC annual or quarterly filing available before the decision date and at most 150 days old. Require 253 timely sessions and at least ten positive-volume days in the latest 20 sessions.
- Keep the most liquid eligible share class per issuer, measured by median dollar turnover over 63 sessions. Among the 100 most liquid issuers, rank annualized filed net income and add 0.10 percentile units for names in the previous earnings basket. Select up to 30 issuers with at most six in a sector. Set relative weights by the square root of annualized filed earnings. [Fundamental indexation research](https://doi.org/10.2469/faj.v61.n2.2718)
- Form the two existing baskets independently. Combine the three proposals and merge share classes by issuer. By default, select up to 25 positions with the largest combined proposals. Dropped weights stay in cash. Cap any issuer at 5% and any sector at 25%, and keep at least 2% in cash. Retain continuing close weights within 15 basis points of target when the caps allow. Use the final close of each exchange week and execute at the next session's open.

In a saved backtest, expand **Why these stocks?** to see each sleeve's proposed contribution and the final target after position and sector limits.

## Paper settings

Select **Earnings-Weighted Diversification · v1.1.0** in **Portfolio → Paper portfolio → Edit settings**. A maximum of 25 positions, a 5% stock cap, a 25% sector cap and a 2% cash reserve match the research sizing policy. Paper preparation applies the saved policy and reconciled closing weights. It carries each sleeve's prior targets forward from the latest completed review under the same account and settings. The first review under a new configuration starts with no prior sleeve targets. Trading version 1.1.0 requires settings and approval matching that version, account and policy. Manual mode also requires approval of each prepared rebalance.

## Backtests and prior qualification

New Research backtests use the 25-position default of v1.1.0. Saved v1.0.0 results retain the original 80-position policy. Performance for the revised default is pending the user's backtest.

The original v1.0.0 protocol froze S&P 500 capture `e4e8e404174a4b277f729c75`, January 2, 2024 through November 27, 2026, $100,000, Higher costs, Strict coverage and ex-date total return. Its historical comparison rules used a positive net lead versus buy-and-hold SPY and a maximum 6% drawdown of the daily strategy-to-SPY net wealth ratio. Development used reused dates ending December 29, 2023. Earlier studies exposed the historical comparison dates for related strategies. Historical roster and sector classifications are partly reconstructed.
