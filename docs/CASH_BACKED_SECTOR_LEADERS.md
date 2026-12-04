# Cash-Backed Sector Leaders

Cash-Backed Sector Leaders v1.0.0 is a research strategy that holds up to 25 S&P 500 stocks. It favors companies with cash reserves, higher returns on assets and slower asset growth when their sectors show relative price strength.

## Weekly decisions

1. Start with the 100 most liquid eligible issuers by median daily dollar volume over 63 sessions. Require a complete 253-session price history and positive net income from the most recent comparable original 10-Q or 10-K filed before the decision date and within the last 150 calendar days. Keep one share class per issuer.
2. Average three percentile ranks. Cash reserves are cash divided by assets. Capital discipline averages the ranks of higher annualized return on assets and slower year-over-year asset growth. Sector strength uses the median 63-session log total return in each sector relative to SPY, measured across the liquidity screen before excluding companies with incomplete balance sheets. Ties share ranks.
3. Add 0.10 to the score of continuing names. Hold up to 25 stocks and six per sector. Weight by median dollar volume to the power of 0.35, capped at 5% per stock and 25% per sector with at least 2% in cash. Keep a continuing stock's close weight within 15 basis points of target when the limits allow. Place simulated orders at the next regular market open.

**Why these stocks?** shows the filed cash and asset ratios, asset growth, sector performance and target weight for each saved decision. The filing link identifies the original statement used in the ranking.

## Development results

| Measure | Higher-cost result |
| --- | ---: |
| Annualized return across the three scored windows | 16.52% |
| Matched SPY annualized return | 13.38% |
| Annualized lead versus SPY | +3.14 percentage points |
| Maximum drawdown in the strategy-to-SPY wealth ratio | 8.41% |
| Windows ahead of SPY | 3 of 3 |

The three independently started windows ran from July 2020 through December 2023. The annualized leads were +1.02, +2.85 and +5.26 percentage points. The strategy gained 3.33 points more than a comparison using only the same accounting inputs. It held a positive lead after doubling costs, adding an execution session and removing its two largest contributing issuers, Wells Fargo and Broadcom. All 22 registered parameter neighbors led SPY. The information ratio was 0.44 against the 0.50 reporting target.

The continuous January 2017–December 2023 run led by 1.65 annualized points and had 12.68% maximum relative drawdown. The 10% development gate applies to the chained scored windows. Two historical corporate-action fills in the continuous run had unavailable trailing dollar volume. Historical rosters and sector labels include reconstructed records. Reused development dates and the historical comparison dates carry prior research exposure.

## Historical validation

Use **Research → Validation** with the frozen **Cash-Backed Sector Leaders v1.0.0** recipe. Select S&P 500 snapshot `e4e8e404174a4b277f729c75`, set development start to January 3, 2017 and reserve January 2, 2024 through November 27, 2026 for the historical comparison at $100,000. The form pins Higher costs, Strict coverage and ex-date total return. The historical success rule is a positive net lead over SPY with a maximum relative drawdown of 10%. Review any displayed prior date exposure. The historical comparison is user-owned. Cash-Backed Sector Leaders is available for Research.
