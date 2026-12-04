"""A weekly portfolio combining liquidity and payout-stability targets."""

from collections import defaultdict
from dataclasses import replace
from decimal import ROUND_DOWN, Decimal

from . import calendar
from .domain import ONE, ZERO, RankedStock, ResearchError
from .liquidity_volatility import LiquidityVolatilityRotation
from .payout_stability import PayoutStability

STRATEGY_ID = "liquidity_payout_balance"
SLEEVE_POSITIONS = 25
HOLD_BAND = Decimal(".0015")
WEIGHT_UNIT = Decimal(".000000001")


def _blend_targets(results, policy, current_weights):
    proposals = defaultdict(Decimal)
    sources = defaultdict(dict)
    stocks = {}
    for sleeve, (ranked, _, targets, _, _) in results.items():
        stocks.update((stock.symbol, stock) for stock in ranked)
        for symbol, weight in targets.items():
            contribution = weight * Decimal(".5")
            proposals[symbol] += contribution
            sources[symbol][sleeve] = str(contribution)

    by_issuer = defaultdict(list)
    for symbol in proposals:
        cik = stocks[symbol].components["cik"]
        if not cik:
            raise ResearchError(
                f"A funded target has no dated issuer identity: {symbol}."
            )
        by_issuer[str(cik).zfill(10)].append(symbol)
    listings = {}
    for issuer, siblings in by_issuer.items():
        chosen = min(siblings, key=lambda symbol: (-proposals[symbol], symbol))
        listings[chosen] = (issuer, sorted(siblings))

    desired = {
        symbol: sum(proposals[name] for name in siblings)
        for symbol, (_, siblings) in listings.items()
    }
    selected = sorted(desired, key=lambda symbol: (-desired[symbol], symbol))[
        : policy.positions
    ]
    sector_weights = defaultdict(Decimal)
    targets = {}
    invested = ZERO
    budget = ONE - policy.cash_reserve
    for symbol in sorted(selected):
        sector = stocks[symbol].sector
        weight = min(
            desired[symbol],
            policy.max_weight,
            policy.sector_cap - sector_weights[sector],
            budget - invested,
        ).quantize(WEIGHT_UNIT, rounding=ROUND_DOWN)
        if weight > ZERO:
            targets[symbol] = weight
            sector_weights[sector] += weight
            invested += weight

    retained = 0
    for symbol, target in targets.items():
        held = current_weights.get(symbol, ZERO).quantize(
            WEIGHT_UNIT, rounding=ROUND_DOWN
        )
        change = held - target
        sector = stocks[symbol].sector
        if (
            ZERO < held <= policy.max_weight
            and ZERO < abs(change) <= HOLD_BAND
            and sector_weights[sector] + change <= policy.sector_cap
            and invested + change <= budget
        ):
            targets[symbol] = held
            sector_weights[sector] += change
            invested += change
            retained += 1

    ranked = [
        RankedStock(
            symbol,
            float(weight),
            stocks[symbol].sector,
            {
                "issuer": listings[symbol][0],
                "sleeve_contributions": {
                    name: sources[name] for name in listings[symbol][1]
                },
            },
        )
        for symbol, weight in sorted(
            targets.items(), key=lambda item: (-item[1], item[0])
        )
    ]
    return ranked, targets, retained


class LiquidityPayoutBalance:
    """Build both sleeves independently and send the aggregate targets to one ledger."""

    def __init__(self, dataset):
        self.models = {
            "liquidity": LiquidityVolatilityRotation(dataset),
            "payout": PayoutStability(dataset),
        }
        self.previous = {name: () for name in self.models}

    def decision(self, day, policy, incumbents=(), *, current_weights=None):
        sleeve_policy = replace(policy, positions=SLEEVE_POSITIONS)
        results, sources = {}, {}
        for name, model in self.models.items():
            result = model.decision(day, sleeve_policy, self.previous[name])
            _, _, targets, _, audit = result
            self.previous[name] = tuple(targets)
            results[name] = result
            sources[name] = {**audit, "funded": len(targets)}
        ranked, targets, retained = _blend_targets(
            results, policy, current_weights or {}
        )
        shared_screen = sources["liquidity"]
        return (
            ranked,
            [],
            targets,
            [],
            {
                "members": shared_screen["members"],
                "assessed": shared_screen["assessed"],
                "factors": shared_screen["factors"],
                "sleeves": sources,
                "retained_weights": retained,
            },
        )

    def weekly_review(self, latest, policy):
        days = self.models["liquidity"].days
        decisions = calendar.weekly_review_sessions(days, latest, 253)
        if not decisions:
            raise ResearchError(
                "A weekly review needs 253 complete sessions and a completed exchange week."
            )
        for day in decisions[:-1]:
            self.decision(day, policy)
        return decisions[-1], self.decision(decisions[-1], policy)
