# Cash-Backed Sector Leaders

This strategy is archived in Aperture. The rules and development evidence below are retained for reference.

Cash-Backed Sector Leaders v1.2.0 is a research strategy that holds up to 20 S&P 500 stocks. It favors companies with cash reserves, higher returns on assets and slower asset growth when their sectors show relative price strength.

## Weekly decisions

1. Start with the 100 most liquid eligible issuers by median daily dollar volume over 63 sessions. Require a complete 253-session price history and positive net income from the most recent comparable original 10-Q or 10-K filed before the decision date and within the last 150 calendar days. Keep one share class per issuer.
2. Average three percentile ranks. Cash reserves are cash divided by assets. Capital discipline averages the ranks of higher annualized return on assets and slower year-over-year asset growth. Sector strength uses the median 63-session log total return in each sector relative to SPY, measured across the liquidity screen before excluding companies with incomplete balance sheets. Ties share ranks.
3. Add 0.10 to the score of continuing names. Hold up to 20 stocks and six per sector. Weight by median dollar volume to the power of 0.35, capped at 6% per stock and 25% per sector with at least 3% in cash. Keep a continuing stock's close weight within 15 basis points of target when the limits allow. Place simulated orders at the next regular market open.

**Why these stocks?** shows the filed cash and asset ratios, asset growth, sector performance and target weight for each saved decision. The filing link identifies the original statement used in the ranking.

## v1.0.0 development results

The results below used the original 25-position portfolio limit.

| Measure | Higher-cost result |
| --- | ---: |
| Annualized return across the three scored windows | 16.52% |
| Matched SPY annualized return | 13.38% |
| Annualized lead versus SPY | +3.14 percentage points |
| Maximum drawdown in the strategy-to-SPY wealth ratio | 8.41% |
| Windows ahead of SPY | 3 of 3 |

The three independently started windows ran from July 2020 through December 2023. The annualized leads were +1.02, +2.85 and +5.26 percentage points. The strategy gained 3.33 points more than a comparison using only the same accounting inputs. It held a positive lead after doubling costs, adding an execution session and removing its two largest contributing issuers, Wells Fargo and Broadcom. All 22 registered parameter neighbors led SPY. The information ratio was 0.44 against the 0.50 reporting target.

The continuous January 2017–December 2023 run led by 1.65 annualized points and had 12.68% maximum relative drawdown. The 10% development gate applies to the chained scored windows. Two historical corporate-action fills in the continuous run had unavailable trailing dollar volume. Historical rosters and sector labels include reconstructed records. Reused development dates and the historical comparison dates carry prior research exposure.

## Original v1.0.0 historical protocol

The user-owned protocol specified S&P 500 snapshot `e4e8e404174a4b277f729c75`, a January 3, 2017 development start and a January 2, 2024 through November 27, 2026 historical comparison at $100,000 with Higher costs, Strict coverage and ex-date total return. The historical success rule required a positive net lead over SPY with a maximum relative drawdown of 10%. A new protocol in Aperture freezes v1.2.0.
