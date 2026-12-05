"""Shared filed-income, trailing-liquidity and sector signals."""

from bisect import bisect_left
from datetime import timedelta

import numpy as np

from .earnings_tracker import WeeklyIncomeResearch


def midrank_percentiles(values):
    if len(values) < 2:
        return np.full(len(values), 0.5)
    _, inverse, counts = np.unique(values, return_inverse=True, return_counts=True)
    starts = np.cumsum(counts) - counts
    return (2 * starts + counts - 1)[inverse] / (2 * (len(values) - 1))


class LiquidIncomeResearch(WeeklyIncomeResearch):
    def __init__(self, dataset):
        super().__init__(dataset)
        self.market = self.returns[:, self.index["SPY"]]
        self.dollar_volume = np.full(self.returns.shape, np.nan)
        for symbol, bars in dataset.bars.items():
            column = self.index[symbol]
            for bar in bars:
                if bar.volume > 0:
                    self.dollar_volume[self.dates[bar.session], column] = (
                        float(bar.close) * bar.volume
                    )

    def _prior_assets(self, cik, report, day):
        if not report.prior_end:
            return None
        dates, reports = self.reports.get(cik, ((), ()))
        deadline = bisect_left(dates, day)
        for previous in reversed(reports[:deadline]):
            if (
                previous.assets
                and previous.assets > 0
                and abs(previous.end - report.prior_end) <= timedelta(days=7)
            ):
                return previous.assets
        return None

    def _liquid_pool(self, candidates, window, limit):
        names = sorted(candidates)
        columns = [self.index[name] for name in names]
        volume = np.nanmedian(self.dollar_volume[window, :][:, columns], axis=0)
        by_issuer = {}
        for index in np.argsort(-volume, kind="stable"):
            symbol = names[index]
            cik = candidates[symbol][0]
            if cik and np.isfinite(volume[index]) and volume[index] > 0:
                by_issuer.setdefault(cik, (symbol, volume[index]))
            if len(by_issuer) == limit:
                break
        return sorted(by_issuer.values())

    def _sector_strength(self, window, columns, sectors):
        own_excess = (
            self.returns[window, :][:, columns] - self.market[window, None]
        ).sum(axis=0)
        finite = np.isfinite(own_excess)
        medians = {
            sector: np.median(own_excess[(sectors == sector) & finite])
            for sector in set(sectors[finite])
        }
        trend = np.asarray([medians.get(sector, np.nan) for sector in sectors])
        return own_excess, trend
