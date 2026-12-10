# Sector Peer Catch-up

This strategy is archived in Aperture. The rules and development evidence below are retained for reference.

Version 1.0.0 was available under Research. Each week the strategy looks for stocks that lagged a broad positive move among their sector peers. It reviews eligibility every week and normally changes the stock list every four weeks.

## Rule

For each eligible S&P 500 stock, sum 21 sessions of split- and distribution-aware daily log returns and subtract SPY's equivalent return. Compute the median excess return of the stock's other sector peers. When that median is positive and the stock trails it, score the stock by multiplying the median by the size of its lag. Cap the lag at the median. Other stocks have a zero score.

The strategy keeps the most liquid share class per issuer by 63-session median dollar volume. Each available sector receives a slot. The remaining slots go to sectors by trailing dollar liquidity relative to the number of slots already allocated. Within each sector, higher scores rank first. Dollar liquidity and ticker break ties. On a four-week refresh or loss of eligibility, it selects a new basket. On intervening weeks it keeps eligible names and restores target weights at the next regular open.

The shared allocation limits are 20 stocks, 6% per stock, 25% per sector, and at least 3% target cash. A sector receives at most five slots. The portfolio is long-only and unleveraged.

## Research and validation

1. Use a historical S&P 500 Research snapshot with SPY and at least 63 trading sessions of warm-up data. The strategy includes the frozen sector archive through December 29, 2023.
2. For a period after 2023, use **Data → Update a saved dataset → More refresh options → Add dated sectors**. Use the resulting Research snapshot with the coverage through the intended last session. The action records immutable dated sector revisions while reusing the selected snapshot's prices and filings.
3. Use **Research → Strategy library → Sector Peer Catch-up → Backtest** for historical research. For the reserved comparison, use **Research → Validation**, choose Sector Peer Catch-up, and freeze the period from January 2, 2024 through the snapshot's last complete common trading session. Use $100,000, Higher costs, Strict coverage and ex-date total-return accounting. The final test remains locked until explicitly released.

Dated sector records come from monthly public revisions of the S&P 500 constituents page. A label can enter a signal only after its revision timestamp. A constituent with no visible issuer and sector evidence is excluded from the signal. The source is retrospective evidence of public classifications and can lag actual index changes. It does not certify a point-in-time S&P membership or GICS feed. The bundled pre-2024 archive retains revision IDs, publication timestamps and source-text digests. [Source and revision history](https://en.wikipedia.org/w/index.php?title=List_of_S%26P_500_companies&action=history) · [Source license](https://creativecommons.org/licenses/by-sa/4.0/)

## Development evidence and exception

The frozen three-window 2019–2023 replay at Higher costs earned 21.43% annualized versus 16.63% for SPY. The lead was 4.81 annualized percentage points and the maximum SPY-relative drawdown was 9.39%. Weicheng accepted this version for Research as a one-time exception to the 8% development cap. The underlying rule and results were preserved. The dates had prior research exposure and the January 2024 onward results remain reserved for the user. The strategy is Research-only.
