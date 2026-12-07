# Balance Sheet and Stable Liquidity

This strategy is archived in Aperture. The rules and development evidence below are retained for reference.

Balance Sheet and Stable Liquidity v1.2.0 is a research strategy for dated S&P 500 membership. It allocates one third each to three stock baskets with different selection rules. All baskets require positive comparable net income from an original 10-Q or 10-K filed before the decision and within the previous 150 days. Issuers need 253 timely price sessions through the close and at least ten positive-volume sessions in the latest 20.

| Basket | Screen and rank |
| --- | --- |
| Cash reserves | Among the 80 issuers with the highest median daily dollar turnover over 63 sessions, rank cash divided by positive total assets. |
| Sector discipline | Among the 100 issuers with the highest median daily dollar turnover over 63 sessions, give half the score to trailing sector strength and half to capital discipline. Sector strength is the median 63-session total log return in excess of SPY among eligible peers in the sector. Capital discipline averages the ranks of annualized filed net income divided by assets and slower comparable year-over-year asset growth. |
| Stable liquidity | Among the 110 issuers with the highest median daily dollar turnover over 20 sessions, rank median dollar turnover divided by the square root of the 20-session standard deviation of daily total log returns. The daily volatility floor is 0.10%. |

Each basket keeps the most liquid eligible listing per issuer. A rank credit of 8 percentile points in cash reserves and 10 points in the other baskets helps retain prior selections. Each sleeve selects up to 25 issuers and up to six per sector. Its weights scale with median dollar turnover raised to the power 0.35, subject to the portfolio limits. An issuer with a missing required input is unavailable to that sleeve.

Aperture combines the proposals and merges share classes to the listing with the highest proposed weight. Version 1.2.0 selects up to 20 stocks by combined proposed weight, using eligible stocks from sectors with available capacity when needed. It reallocates the available budget across the selected names when the stock count clips the combined basket. Issuers are capped at 6%, sectors at 25%, and the target cash floor is 3%. A continuing position can retain its current close weight within 15 basis points of target when the limits allow. Decisions are weekly after the close, and fills are modeled at the next regular open.

## v1.0.0 development results

The results below used the original 75-position portfolio limit.

The three Higher-cost development windows ending December 29, 2023 earned 16.01% chained annualized versus 13.38% for investable SPY, a lead of 2.63 percentage points. Maximum drawdown in the strategy-to-SPY wealth ratio was 6.16%. Two windows beat SPY, and the information ratio was 0.55. The lead remained positive at doubled modeled costs, with opening fills delayed a session, and with Nvidia and Broadcom excluded. Excluding those issuers reduced the annualized lead to 0.14 points. All 42 prespecified parameter neighbors led SPY. The continuous 2017–2023 replay earned 14.80% annualized versus 13.09% for SPY, with relative drawdown of 8.69% and two calendar years behind SPY.

The development dates have been used for earlier research. The strategy uses reconstructed membership and some historical sector fallbacks. The continuous diagnostic included two corporate-event trades without observed trailing dollar volume. All scored and required stress fills had observed trailing dollar volume.

## Original v1.0.0 user-owned historical protocol

The protocol specified S&P 500 snapshot `e4e8e404174a4b277f729c75` from January 2, 2024 through November 27, 2026, $100,000 starting capital, Higher costs, Strict coverage and ex-date total-return accounting. The historical comparison required a positive net lead over SPY and no more than 10% benchmark-relative drawdown. Earlier strategies were evaluated on these historical dates. A new protocol in Aperture freezes v1.2.0.
