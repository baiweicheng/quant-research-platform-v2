"""Combine cash reserves, sector capital discipline and stable stock liquidity."""

from collections import Counter
from dataclasses import replace
from decimal import Decimal

import numpy as np

from . import calendar
from .domain import RankedStock, ResearchError
from .liquid_income import LiquidIncomeResearch, midrank_percentiles
from .portfolio import blend_sleeve_targets, target_weights
from .sectors import sectors_on

STRATEGY_ID = "balance_sheet_and_stable_liquidity"
SLEEVE_POSITIONS = 25
HOLD_BAND = Decimal(".0015")
LIQUIDITY_POWER = Decimal(".35")


class BalanceSheetStableLiquidity(LiquidIncomeResearch):
    def __init__(self, dataset):
        super().__init__(dataset)
        self.previous = {"cash": (), "sector": (), "stable": ()}

    def _asset_growth(self, cik, report, day):
        if not report.assets or report.assets <= 0 or not report.prior_end:
            return np.nan
        previous = self._prior_assets(cik, report, day)
        return report.assets / previous - 1 if previous else np.nan

    def _sector_scores(self, pool, candidates, labels, end, day):
        columns = [self.index[symbol] for symbol, _ in pool]
        sectors = np.asarray([labels.get(symbol, "Unknown") for symbol, _ in pool])
        own_excess, trend = self._sector_strength(
            slice(end - 63, end), columns, sectors
        )
        profitability, contraction = [], []
        for symbol, _ in pool:
            cik, report = candidates[symbol]
            profitability.append(
                report.scale / report.assets
                if report.assets and report.assets > 0
                else np.nan
            )
            contraction.append(-self._asset_growth(cik, report, day))
        roa, low_growth = np.asarray(profitability), np.asarray(contraction)
        usable = (
            np.isfinite(own_excess)
            & np.isfinite(trend)
            & np.isfinite(roa)
            & np.isfinite(low_growth)
        )
        capital = 0.5 * midrank_percentiles(roa[usable]) + 0.5 * midrank_percentiles(
            low_growth[usable]
        )
        return usable, 0.5 * capital + 0.5 * midrank_percentiles(trend[usable])

    def _stable_scores(self, pool, end):
        columns = [self.index[symbol] for symbol, _ in pool]
        volatility = self.returns[end - 20 : end, columns].std(axis=0)
        usable = np.isfinite(volatility)
        volume = np.array([volume for _, volume in pool])
        score = volume[usable] / np.maximum(volatility[usable], 0.001) ** 0.5
        return usable, midrank_percentiles(score)

    @staticmethod
    def _cash_scores(pool, candidates):
        reserves = []
        for symbol, _ in pool:
            _, report = candidates[symbol]
            valid = (
                report.assets
                and report.assets > 0
                and report.cash is not None
                and report.cash >= 0
            )
            reserves.append(report.cash / report.assets if valid else np.nan)
        ratios = np.asarray(reserves)
        usable = np.isfinite(ratios)
        return usable, midrank_percentiles(ratios[usable])

    def _allocate(self, pool, usable, scores, candidates, labels, audit, name, policy):
        active = [row for row, valid in zip(pool, usable, strict=True) if valid]
        ranked = []
        counts = Counter()
        previous = self.previous[name]
        bonus = 0.08 if name == "cash" else 0.10
        scores = scores + bonus * np.isin([symbol for symbol, _ in active], previous)
        for i in np.argsort(-scores, kind="stable"):
            symbol, volume = active[i]
            sector = labels.get(symbol, "Unknown")
            if counts[sector] >= 6:
                continue
            counts[sector] += 1
            ranked.append(
                RankedStock(
                    symbol,
                    float(scores[i]),
                    sector,
                    {
                        "cik": candidates[symbol][0],
                        "median_dollar_volume": str(volume),
                    },
                )
            )
            if len(ranked) == policy.positions:
                break
        targets, notes = target_weights(
            ranked,
            policy,
            weight_by_liquidity=True,
            liquidity_power=LIQUIDITY_POWER,
        )
        self.previous[name] = tuple(targets)
        return (
            ranked,
            [],
            targets,
            notes,
            {
                **audit,
                "pool": len(pool),
                "usable": len(active),
                "funded": len(targets),
            },
        )

    def decision(self, day, policy, incumbents=(), *, current_weights=None):
        candidates, excluded, audit = self._candidates(day)
        labels = sectors_on(self.dataset, day)
        end = self.dates[day] + 1
        subpolicy = replace(policy, positions=SLEEVE_POSITIONS)
        cash_pool = self._liquid_pool(candidates, slice(end - 63, end), 80)
        sector_pool = self._liquid_pool(candidates, slice(end - 63, end), 100)
        stable_pool = self._liquid_pool(candidates, slice(end - 20, end), 110)
        cash = self._cash_scores(cash_pool, candidates)
        sector = self._sector_scores(sector_pool, candidates, labels, end, day)
        stable = self._stable_scores(stable_pool, end)
        results = {
            "cash": self._allocate(
                cash_pool,
                *cash,
                candidates,
                labels,
                audit,
                "cash",
                subpolicy,
            ),
            "sector": self._allocate(
                sector_pool, *sector, candidates, labels, audit, "sector", subpolicy
            ),
            "stable": self._allocate(
                stable_pool, *stable, candidates, labels, audit, "stable", subpolicy
            ),
        }
        ranked, targets, retained = blend_sleeve_targets(
            results,
            dict.fromkeys(results, Decimal(1) / 3),
            policy,
            current_weights or {},
            band=HOLD_BAND,
        )
        audit = {
            **audit,
            "sleeves": {name: result[4] for name, result in results.items()},
            "retained_weights": retained,
        }
        return ranked, excluded, targets, [], audit

    def weekly_review(self, latest, policy):
        decisions = calendar.weekly_review_sessions(self.days, latest, 253)
        if not decisions:
            raise ResearchError(
                "A weekly review needs 253 complete sessions and a completed exchange week."
            )
        for day in decisions[:-1]:
            self.decision(day, policy)
        return decisions[-1], self.decision(decisions[-1], policy)
