"""Weekly operating efficiency and quiet accumulation with volatility-budgeted sizing."""

from collections import Counter
from collections.abc import Mapping
from decimal import ROUND_DOWN, Decimal

import numpy as np

from .domain import RankedStock
from .earnings_tracker import (
    WeeklyIncomeResearch,
    filing_components,
    ordinal_percentiles,
)
from .portfolio import target_weights
from .sectors import sectors_on
from .signals import percentile_ranks

STRATEGY_ID = "operating_efficiency_volatility"
LIQUID_POOL = 70
FUNDAMENTAL_WEIGHT = 0.60
TECHNICAL_WEIGHT = 0.40
RISK_AVERSION = 2
INCUMBENT_ADVANTAGE = 0.04
MAX_PER_SECTOR = 5
MAX_POSITIONS = 25
VOL_FLOOR = 1e-4
BENCHMARK_BETA = 0.98
REBALANCE_BAND = Decimal("0.0025")
WEIGHT_UNIT = Decimal("0.000000001")


def _operating_metrics(report):
    """Return asset turnover, cash intensity, and comparable revenue growth."""
    assets, cash, rev, prev_rev = (
        report.assets,
        report.cash,
        report.revenue,
        report.prior_revenue,
    )
    if (
        assets is None
        or cash is None
        or rev is None
        or prev_rev is None
        or not report.start
        or not report.end
        or assets <= 0
        or cash < 0
        or rev <= 0
        or prev_rev <= 0
    ):
        return None
    days_span = (report.end - report.start).days + 1
    if days_span <= 0:
        return None
    rev_ann = rev * 365.0 / days_span
    turnover = rev_ann / assets
    cash_to_assets = cash / assets
    rev_growth = (rev - prev_rev) / max(rev, prev_rev)
    return turnover, cash_to_assets, rev_growth


def _rank_array(symbols, values):
    ranks = ordinal_percentiles(dict(zip(symbols, values)))
    return np.array([ranks[s] for s in symbols], dtype=np.float64)


def _sector_ranks(values, sectors):
    ranks = np.empty_like(values)
    for sector in sorted(set(sectors)):
        peers = np.flatnonzero(sectors == sector)
        for column in range(values.shape[1]):
            sector_ranks = percentile_ranks(dict(zip(peers, values[peers, column])))
            ranks[peers, column] = [sector_ranks[i] for i in peers]
    return ranks.mean(axis=1)


def _select_diversified(residual, forecast, sectors, issuers, incumbents, positions):
    """Greedy utility selection capping issuer exposure at 1 and sectors at MAX_PER_SECTOR."""
    allowed = np.ones(len(forecast), dtype=bool)
    total = np.zeros((len(residual), 1))
    selected = []
    counts = Counter()
    benefit = forecast + INCUMBENT_ADVANTAGE * incumbents
    for size in range(1, positions + 1):
        if not np.any(allowed):
            break
        loss = np.mean((total + residual) ** 2, axis=0)
        utility = benefit - RISK_AVERSION * 252 / (2 * size) * loss
        best = int(np.argmax(np.where(allowed, utility, -np.inf)))
        selected.append(best)
        total += residual[:, best, None]
        allowed &= issuers != issuers[best]
        counts[sectors[best]] += 1
        if counts[sectors[best]] >= MAX_PER_SECTOR:
            allowed &= sectors != sectors[best]
    return selected


def _risk_budget(targets, current_weights, returns, market, labels, policy):
    """Budget estimated portfolio risk and retain small feasible close-weight differences."""
    symbols = list(targets)
    if not symbols:
        return targets, None
    returns, market = np.expm1(returns), np.expm1(market)
    spy_vol = float(market.std())

    def daily_vol(weights):
        return float((returns @ np.array([float(w) for w in weights])).std())

    weights = list(targets.values())
    initial_vol = daily_vol(weights)
    if initial_vol > spy_vol:
        scale = Decimal(str(spy_vol / initial_vol))
        weights = [
            (weight * scale).quantize(WEIGHT_UNIT, rounding=ROUND_DOWN)
            for weight in weights
        ]
    retained = 0
    for i, symbol in enumerate(symbols):
        old = current_weights.get(symbol, Decimal(0)).quantize(
            WEIGHT_UNIT, rounding=ROUND_DOWN
        )
        change = old - weights[i]
        if not (0 < old <= policy.max_weight and 0 < abs(change) <= REBALANCE_BAND):
            continue
        if sum(weights) + change > 1 - policy.cash_reserve:
            continue
        if (
            sum(weight for weight, label in zip(weights, labels) if label == labels[i])
            + change
            > policy.sector_cap
        ):
            continue
        candidate = weights.copy()
        candidate[i] = old
        if daily_vol(candidate) <= spy_vol:
            weights = candidate
            retained += 1
    annualize = 252**0.5
    return {s: w for s, w in zip(symbols, weights) if w > 0}, {
        "estimated_volatility": daily_vol(weights) * annualize,
        "unscaled_volatility": initial_vol * annualize,
        "spy_volatility": spy_vol * annualize,
        "retained_weights": retained,
    }


class OperatingEfficiencyVolatility(WeeklyIncomeResearch):
    """Rank liquid profitable issuers by operating efficiency and calm accumulation."""

    def __init__(self, dataset):
        super().__init__(dataset)
        self.dollars = np.full(self.returns.shape, np.nan)
        self.intraday = np.full(self.returns.shape, np.nan)
        self.overnight = np.full(self.returns.shape, np.nan)
        for symbol, bars in dataset.bars.items():
            j = self.index[symbol]
            prev = None
            for bar in bars:
                i = self.dates[bar.session]
                close = float(bar.close)
                open_px = float(bar.open)
                self.dollars[i, j] = close * bar.volume
                if open_px > 0 and close > 0:
                    self.intraday[i, j] = np.log(close / open_px)
                if prev is not None and i > 0 and prev.session == self.days[i - 1]:
                    div = float(bar.research_dividend or bar.dividend) + float(
                        bar.research_distribution
                    )
                    prev_close = float(prev.close)
                    adj_open = open_px + div
                    if prev_close > 0 and adj_open > 0 and float(bar.split) > 0:
                        self.overnight[i, j] = np.log(
                            float(bar.split) * adj_open / prev_close
                        )
                prev = bar

    def decision(self, day, policy, incumbents=(), *, current_weights=None):
        filings, excluded, audit = self._candidates(day)

        usable = []
        unavailable = 0
        for symbol in sorted(filings):
            cik, report = filings[symbol]
            metrics = _operating_metrics(report)
            if metrics is None:
                unavailable += 1
                excluded.append(
                    {
                        "symbol": symbol,
                        "reason": "Missing comparable SEC balance-sheet assets, cash, or revenue history.",
                    }
                )
                continue
            usable.append((symbol, cik, report, metrics))

        audit["factors"]["operating_efficiency"] = {
            "positive": len(usable),
            "nonpositive": 0,
            "unavailable": unavailable,
        }
        if not usable:
            return [], excluded, {}, [], audit

        end = self.dates[day] + 1
        js_all = [self.index[sym] for sym, *_ in usable]
        dv_all = np.median(self.dollars[end - 63 : end, js_all], axis=0)

        best_by_cik = {}
        for idx, (symbol, cik, _, _) in enumerate(usable):
            dv = dv_all[idx]
            if not np.isfinite(dv) or dv <= 0:
                continue
            prev = best_by_cik.get(cik)
            if prev is None or dv > dv_all[prev]:
                best_by_cik[cik] = idx

        if not best_by_cik:
            excluded.extend(
                {
                    "symbol": sym,
                    "reason": "No positive 63-session median dollar volume.",
                }
                for sym, *_ in usable
            )
            return [], excluded, {}, [], audit

        pool_idx = sorted(
            best_by_cik.values(), key=lambda i: (-dv_all[i], usable[i][0])
        )[:LIQUID_POOL]
        pool = [usable[i] for i in pool_idx]
        pool_symbols = [row[0] for row in pool]
        pool_js = [self.index[s] for s in pool_symbols]
        dv_pool = np.array([dv_all[i] for i in pool_idx], dtype=np.float64)

        stocks = self.returns[end - 252 : end, pool_js]
        market = self.returns[end - 252 : end, self.index["SPY"]]
        residual_126 = stocks[-126:] - BENCHMARK_BETA * market[-126:, None]

        vol_63 = np.maximum(stocks[-63:].std(axis=0), VOL_FLOOR)
        vol_252 = np.maximum(stocks.std(axis=0), VOL_FLOOR)
        vol_comp = -vol_63 / vol_252
        ker_63 = np.abs(stocks[-63:].sum(axis=0)) / np.maximum(
            np.abs(stocks[-63:]).sum(axis=0), VOL_FLOOR
        )
        intra_63 = np.nan_to_num(self.intraday[end - 63 : end, pool_js], nan=0.0).sum(
            axis=0
        )
        over_63 = np.nan_to_num(self.overnight[end - 63 : end, pool_js], nan=0.0).sum(
            axis=0
        )
        intra_over = intra_63 - over_63

        sectors_as_of = sectors_on(self.dataset, day)
        labels = np.array([sectors_as_of.get(s, "Unknown") for s in pool_symbols])
        fund3 = _sector_ranks(np.array([row[3] for row in pool]), labels)
        tech3 = (
            _rank_array(pool_symbols, vol_comp)
            + _rank_array(pool_symbols, ker_63)
            + _rank_array(pool_symbols, intra_over)
        ) / 3.0
        composite = FUNDAMENTAL_WEIGHT * fund3 + TECHNICAL_WEIGHT * tech3
        forecast = 0.25 * (composite - 0.5)

        issuers = np.array([row[1] for row in pool])
        held = np.isin(pool_symbols, list(incumbents))
        chosen = _select_diversified(
            residual_126.astype(np.float64),
            forecast,
            labels,
            issuers,
            held,
            min(policy.positions, MAX_POSITIONS),
        )

        ranked = []
        weights = {}
        for k in chosen:
            symbol, cik, report, (turnover, cash_a, rev_g) = pool[k]
            ranked.append(
                RankedStock(
                    symbol,
                    float(composite[k]),
                    str(labels[k]),
                    {
                        **filing_components(cik, report),
                        "assets": str(report.assets),
                        "cash": str(report.cash),
                        "revenue": str(report.revenue),
                        "prior_revenue": str(report.prior_revenue),
                        "revenue_concept": report.revenue_concept,
                        "asset_turnover": float(turnover),
                        "cash_to_assets": float(cash_a),
                        "revenue_growth": float(rev_g),
                        "volatility_compression": float(vol_comp[k]),
                        "kaufman_efficiency_ratio": float(ker_63[k]),
                        "intraday_minus_overnight": float(intra_over[k]),
                        "fundamental_pillar": float(fund3[k]),
                        "microstructure_pillar": float(tech3[k]),
                        "median_dollar_volume": str(dv_pool[k]),
                        "volatility_63": float(vol_63[k]),
                        "incumbent": symbol in incumbents,
                    },
                )
            )
            scale = (
                ((dv_pool[k] / 1e9) ** 0.30)
                * (1.0 + 0.5 * float(fund3[k]))
                / ((vol_63[k] / 0.015) ** 0.25)
            )
            weights[symbol] = Decimal(str(float(scale)))

        targets, notes = target_weights(ranked, policy, weight_scales=weights)
        if current_weights is None:
            current_weights = incumbents if isinstance(incumbents, Mapping) else {}
        target_indices = [pool_symbols.index(symbol) for symbol in targets]
        targets, risk = _risk_budget(
            targets,
            current_weights,
            stocks[-63:, target_indices],
            market[-63:],
            labels[target_indices],
            policy,
        )
        if risk is not None:
            audit["volatility_budget"] = risk
            if risk["unscaled_volatility"] > risk["spy_volatility"]:
                notes.append(
                    "Target stock exposure was reduced to the trailing SPY volatility budget."
                )
        excluded.extend(
            {
                "symbol": sym,
                "reason": "Outside the liquid operating-efficiency pool or diversification caps.",
            }
            for sym, *_ in usable
            if sym not in targets
        )
        return ranked, excluded, targets, notes, audit
