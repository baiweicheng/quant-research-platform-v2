"""Weekly selection on cash reserves, capital discipline and sector strength."""

from bisect import bisect_left
from collections import Counter
from datetime import timedelta
from decimal import Decimal

import numpy as np

from .domain import RankedStock
from .earnings_tracker import WeeklyIncomeResearch, filing_components
from .portfolio import retain_small_weights, target_weights
from .sectors import sectors_on

STRATEGY_ID = "cash_backed_sector_leaders"
LIQUID_ISSUERS = 100
LOOKBACK = 63
MAX_POSITIONS = 25
MAX_PER_SECTOR = 6
INCUMBENT_BONUS = 0.10
HOLD_BAND = Decimal("0.0015")
LIQUIDITY_POWER = Decimal("0.35")


def _percentiles(values):
    if len(values) < 2:
        return np.full(len(values), 0.5)
    _, inverse, counts = np.unique(values, return_inverse=True, return_counts=True)
    starts = np.cumsum(counts) - counts
    return (2 * starts + counts - 1)[inverse] / (2 * (len(values) - 1))


class CashBackedSectorLeaders(WeeklyIncomeResearch):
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

    def _financial_inputs(self, cik, report, day):
        if (
            not report.assets
            or report.assets <= 0
            or report.cash is None
            or report.cash < 0
        ):
            return np.nan, np.nan, np.nan
        prior_assets = self._prior_assets(cik, report, day)
        return (
            report.cash / report.assets,
            report.scale / report.assets,
            -(report.assets / prior_assets - 1) if prior_assets else np.nan,
        )

    def _liquid_pool(self, candidates, window):
        names = sorted(candidates)
        columns = [self.index[name] for name in names]
        volume = np.nanmedian(self.dollar_volume[window, :][:, columns], axis=0)
        by_issuer = {}
        for index in np.argsort(-volume, kind="stable"):
            symbol = names[index]
            cik = candidates[symbol][0]
            if cik and np.isfinite(volume[index]) and volume[index] > 0:
                by_issuer.setdefault(cik, (symbol, volume[index]))
            if len(by_issuer) == LIQUID_ISSUERS:
                break
        return sorted(by_issuer.values())

    def decision(self, day, policy, incumbents=(), *, current_weights=None):
        candidates, excluded, audit = self._candidates(day)
        end = self.dates[day] + 1
        window = slice(end - LOOKBACK, end)
        labels = sectors_on(self.dataset, day)
        pool = self._liquid_pool(candidates, window)
        eligible = audit["factors"]["capital_discipline_inputs"] = {
            "positive": 0,
            "nonpositive": 0,
            "unavailable": 0,
        }
        if not pool:
            return [], excluded, {}, [], audit

        symbols, liquidity = zip(*pool, strict=True)
        columns = [self.index[symbol] for symbol in symbols]
        sectors = np.array([labels.get(symbol, "Unknown") for symbol in symbols])
        own_excess = (
            self.returns[window, :][:, columns] - self.market[window, None]
        ).sum(axis=0)
        finite = np.isfinite(own_excess)
        medians = {
            sector: np.median(own_excess[(sectors == sector) & finite])
            for sector in set(sectors[finite])
        }
        trend = np.asarray([medians.get(sector, np.nan) for sector in sectors])
        financial = np.asarray(
            [self._financial_inputs(*candidates[symbol], day) for symbol in symbols]
        )
        cash, returns_on_assets, low_growth = financial.T
        usable = np.isfinite(returns_on_assets + low_growth + cash + trend + own_excess)
        indices = np.flatnonzero(usable)
        eligible["positive"] = len(indices)
        eligible["unavailable"] = len(pool) - len(indices)
        cash_rank = _percentiles(cash[usable])
        capital_rank = 0.5 * _percentiles(
            returns_on_assets[usable]
        ) + 0.5 * _percentiles(low_growth[usable])
        sector_rank = _percentiles(trend[usable])
        sector_share = 1 / 3
        cash_share = (1 - sector_share) / 2
        score = (
            (1 - sector_share - cash_share) * capital_rank
            + cash_share * cash_rank
            + sector_share * sector_rank
        )
        score += INCUMBENT_BONUS * np.isin(np.array(symbols)[indices], list(incumbents))

        counts = Counter()
        selected = []
        max_positions = min(policy.positions, MAX_POSITIONS)
        for pos in np.argsort(-score, kind="stable"):
            idx = indices[pos]
            sector, symbol = str(sectors[idx]), symbols[idx]
            if counts[sector] >= MAX_PER_SECTOR:
                continue
            cik, report = candidates[symbol]
            selected.append(
                RankedStock(
                    symbol,
                    float(score[pos]),
                    sector,
                    {
                        **filing_components(cik, report),
                        "median_dollar_volume": str(liquidity[idx]),
                        "cash_to_assets": float(cash[idx]),
                        "return_on_assets": float(returns_on_assets[idx]),
                        "asset_growth": -float(low_growth[idx]),
                        "sector_excess_return": float(np.expm1(trend[idx])),
                    },
                )
            )
            counts[sector] += 1
            if len(selected) == max_positions:
                break
        targets, notes = target_weights(
            selected, policy, weight_by_liquidity=True, liquidity_power=LIQUIDITY_POWER
        )
        weights, audit["retained_weights"] = retain_small_weights(
            targets,
            current_weights or {},
            {stock.symbol: stock.sector for stock in selected},
            policy,
            band=HOLD_BAND,
        )
        return selected, excluded, weights, notes, audit
