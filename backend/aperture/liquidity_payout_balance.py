"""A weekly portfolio combining liquidity and payout-stability targets."""

from dataclasses import replace
from decimal import Decimal

from . import calendar
from .domain import ResearchError
from .liquidity_volatility import LiquidityVolatilityRotation
from .payout_stability import PayoutStability
from .portfolio import blend_sleeve_targets

STRATEGY_ID = "liquidity_payout_balance"
SLEEVE_POSITIONS = 25
HOLD_BAND = Decimal(".0015")


def _blend_targets(results, policy, current_weights):
    return blend_sleeve_targets(
        results,
        dict.fromkeys(results, Decimal(".5")),
        policy,
        current_weights,
        band=HOLD_BAND,
    )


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
            results,
            policy,
            current_weights or {},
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
