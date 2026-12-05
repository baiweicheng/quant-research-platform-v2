"""Weekly selection on cash reserves, capital discipline and sector strength."""

from collections import Counter
from decimal import Decimal

import numpy as np

from .domain import RankedStock
from .earnings_tracker import filing_components
from .liquid_income import LiquidIncomeResearch, midrank_percentiles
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


class CashBackedSectorLeaders(LiquidIncomeResearch):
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

    def decision(self, day, policy, incumbents=(), *, current_weights=None):
        candidates, excluded, audit = self._candidates(day)
        end = self.dates[day] + 1
        window = slice(end - LOOKBACK, end)
        labels = sectors_on(self.dataset, day)
        pool = self._liquid_pool(candidates, window, LIQUID_ISSUERS)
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
        own_excess, trend = self._sector_strength(window, columns, sectors)
        financial = np.asarray(
            [self._financial_inputs(*candidates[symbol], day) for symbol in symbols]
        )
        cash, returns_on_assets, low_growth = financial.T
        usable = np.isfinite(returns_on_assets + low_growth + cash + trend + own_excess)
        indices = np.flatnonzero(usable)
        eligible["positive"] = len(indices)
        eligible["unavailable"] = len(pool) - len(indices)
        cash_rank = midrank_percentiles(cash[usable])
        capital_rank = 0.5 * midrank_percentiles(
            returns_on_assets[usable]
        ) + 0.5 * midrank_percentiles(low_growth[usable])
        sector_rank = midrank_percentiles(trend[usable])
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
