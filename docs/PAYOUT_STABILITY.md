# Payout Stability research strategies

Aperture offers two weekly, long-only research strategies. Both require positive original comparable 10-Q or 10-K net income, dated historical membership and issuer information, 253 available trading sessions, and at least ten sessions with volume in the latest 20. The portfolio uses one listing per issuer from the 120 most liquid eligible issuers based on 63-session median positive dollar turnover.

- **Payout Stability v1.0.0** ranks the consistency of the four most recent positive cash dividends in 252 sessions. It measures the negative sample coefficient of variation after converting each payout to the decision date's split basis. It assigns half the percentile rank to the score, then adds 0.08 for existing targets.
- **Payout Stability and Post-Distribution Price Strength v1.0.0** uses equal weights on the payout rank and the stock's cumulative log total return relative to SPY during the five sessions after the most recent dividend with five completed observations. It also adds 0.08 for existing targets.

Both require a completed five-session observation and use the same distribution and price-history screen. They select at most 25 stocks and six per sector, weight by median dollar volume raised to 0.35, and enforce a 5% target per issuer, a 25% sector cap and at least 2% target cash. The portfolio updates after the final exchange close each week and trades at the next regular open.

## Development results

The two rules passed the remaining qualification gates under a one-time exception for these previously examined portfolios. The three independent forward windows ran from July 2020 to December 2023. SPY earned 13.38% chained annualized at Higher costs. All leads in the table are annualized percentage points against SPY.

| Strategy | Chained lead | Worst window | Twice costs | One-session delay | Excluding NVDA and AVGO | Positive parameter neighbors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Payout Stability | +5.92 | +0.38 | +4.30 | +6.18 | +3.74 | 13/13 |
| Payout Stability and Post-Distribution Price Strength | +5.33 | −0.17 | +3.36 | +6.01 | +1.51 | 13/13 |

Payout Stability beat its liquidity-ranked comparison by 4.97 points. The combined rule beat its post-distribution price-only comparison by 2.53 points. In the direct comparison, the standalone rule led the combined rule by 0.59 points. These are results on previously examined development dates.

## Using Research

Both strategies appear in **Research → Backtest**. Choose a historical snapshot with SEC income captures, a date range, **Strict** coverage, **Higher** costs and **ex-date** accounting to compare with the research settings.

**Payout Stability** has the single final-validation slot. In **Research → Validation**, select that strategy, name the hypothesis and choose the historical snapshot and dates. Use January 3, 2017 through December 29, 2023 for development and start the final interval in January 2024. Freeze the protocol with $100,000, Strict coverage, ex-date accounting and Higher costs. The final comparison passes if the strategy finishes ahead of matched buy-and-hold SPY after Higher costs and respects the registered risk and execution limits. The release of the reserved test belongs to the user.

Both recipes are research-only. The combined recipe remains available for exploratory backtests. The January 2024 onward final comparison has not been run.
