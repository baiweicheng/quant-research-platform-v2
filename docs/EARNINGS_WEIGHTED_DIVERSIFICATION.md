# Earnings-Weighted Diversification v1.0.0

Earnings-Weighted Diversification is a weekly, long-only US equity strategy in Aperture Research. It allocates 35% of its target budget to an earnings-weighted stock basket and 32.5% each to the existing Liquidity and Volatility Rotation and Payout Stability rules.

## Weekly decisions

- Screen the decision-date S&P 500 roster for positive comparable income in an original SEC annual or quarterly filing available before the decision date and at most 150 days old. Require 253 timely sessions and at least ten positive-volume days in the latest 20 sessions.
- Keep the most liquid eligible share class per issuer, measured by median dollar turnover over 63 sessions. Among the 100 most liquid issuers, rank annualized filed net income and add 0.10 percentile units for names in the previous earnings basket. Select up to 30 issuers with at most six in a sector. Set relative weights by the square root of annualized filed earnings. [Fundamental indexation research](https://doi.org/10.2469/faj.v61.n2.2718)
- Form the two existing baskets independently. Combine the three proposals, merge share classes by issuer, cap any issuer at 5% and any sector at 25%, and keep at least 2% in cash. Retain continuing close weights within 15 basis points of target when the caps allow. Use the final close of each exchange week and execute at the next session's open.

In a saved backtest, expand **Why these stocks?** to see each sleeve's proposed contribution and the final target after position and sector limits.

## Frozen historical comparison

Use the S&P 500 capture `e4e8e404174a4b277f729c75` through November 27, 2026, with $100,000, Higher costs, Strict coverage and ex-date total return. Run the user-owned final comparison in Research → Validation from January 2, 2024 through November 27, 2026. Compare the strategy's net total return with matched buy-and-hold SPY and apply the 6% maximum drawdown cap to the daily strategy-to-SPY net wealth ratio. Exactly 6% passes.

Development used reused dates ending December 29, 2023. Earlier studies exposed the historical confirmation dates for other strategies, including the published sleeves in this portfolio. The new portfolio's performance over that interval remains unknown. Historical roster and sector classifications are partly reconstructed. This version is available for research.
