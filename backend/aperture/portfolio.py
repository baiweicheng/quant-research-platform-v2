"""One target-construction policy shared by backtests and weekly reviews."""

from collections import defaultdict
from collections.abc import Mapping
from decimal import ROUND_DOWN, Decimal

from .domain import (
    MAX_PORTFOLIO_POSITIONS,
    ONE,
    ZERO,
    Policy,
    RankedStock,
    ResearchError,
)


def retain_small_weights(targets, current_weights, sectors, policy, *, band):
    """Keep continuing close weights inside a no-trade band and portfolio limits."""
    weights = targets.copy()
    retained = 0
    for symbol, target in targets.items():
        held = current_weights.get(symbol, ZERO).quantize(
            Decimal("0.000000001"), rounding=ROUND_DOWN
        )
        change = held - target
        if not (ZERO < held <= policy.max_weight and ZERO < abs(change) <= band):
            continue
        if sum(weights.values()) + change > ONE - policy.cash_reserve:
            continue
        sector = sectors[symbol]
        sector_weight = sum(w for name, w in weights.items() if sectors[name] == sector)
        if sector_weight + change <= policy.sector_cap:
            weights[symbol] = held
            retained += 1
    return weights, retained


def uses_liquidity_weights(recipe: dict, ranked: list[RankedStock]) -> bool:
    return recipe.get("weight_by_liquidity", False) and (
        not ranked or ranked[0].components.get("market_state") != "weak"
    )


def _selected_targets(ranked: list[RankedStock], policy: Policy) -> list[RankedStock]:
    selected = ranked[: policy.positions]
    if len(ranked) <= policy.positions or policy.positions > MAX_PORTFOLIO_POSITIONS:
        return selected
    sector_counts = defaultdict(int)
    for stock in selected:
        sector_counts[stock.sector or "Unknown"] += 1
    capacity = sum(
        min(count * policy.max_weight, policy.sector_cap)
        for count in sector_counts.values()
    )
    if capacity >= ONE - policy.cash_reserve:
        return selected

    # Preserve rank order while giving unused slots to sectors that can still
    # accept weight. Keep the original names when no substitutes are eligible.
    selected, deferred = [], []
    sector_counts.clear()
    for stock in ranked:
        sector = stock.sector or "Unknown"
        if sector_counts[sector] * policy.max_weight >= policy.sector_cap:
            deferred.append(stock)
            continue
        selected.append(stock)
        sector_counts[sector] += 1
        if len(selected) == policy.positions:
            return selected
    return selected + deferred[: policy.positions - len(selected)]


def target_weights(
    ranked: list[RankedStock],
    policy: Policy,
    *,
    weight_by_liquidity: bool = False,
    liquidity_power: Decimal | None = None,
    weight_scales: Mapping[str, Decimal] | None = None,
) -> tuple[dict[str, Decimal], list[str]]:
    selected = _selected_targets(ranked, policy)
    weights = {stock.symbol: ZERO for stock in selected}
    sectors = {stock.symbol: stock.sector or "Unknown" for stock in selected}
    remaining = ONE - policy.cash_reserve
    active = set(weights)
    scales = {
        symbol: ONE if weight_scales is None else weight_scales[symbol]
        for symbol in weights
    }
    if weight_by_liquidity and selected:
        volume = {
            stock.symbol: Decimal(stock.components["median_dollar_volume"])
            for stock in selected
        }
        liquidity = {
            symbol: value.sqrt() if liquidity_power is None else value**liquidity_power
            for symbol, value in volume.items()
        }
        largest = max(liquidity.values())
        scales = {symbol: value / largest for symbol, value in liquidity.items()}
    epsilon = Decimal("0.000000000001")
    while active and remaining > epsilon:
        sector_weights: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for symbol, weight in weights.items():
            sector_weights[sectors[symbol]] += weight
        ordered_active = sorted(active)
        sector_scales: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for symbol in ordered_active:
            sector_scales[sectors[symbol]] += scales[symbol]
        total_scale = sum(sector_scales.values(), ZERO)
        # Allocate proportionally until a cap binds, then redistribute across
        # the remaining names without changing the original ranking.
        increment = min(
            remaining / total_scale,
            *(
                (policy.max_weight - weights[symbol]) / scales[symbol]
                for symbol in ordered_active
            ),
            *(
                (policy.sector_cap - sector_weights[sector]) / scale
                for sector, scale in sector_scales.items()
            ),
        )
        if increment <= epsilon:
            break
        for symbol in ordered_active:
            weights[symbol] += increment * scales[symbol]
        remaining -= increment * total_scale
        active = {
            symbol
            for symbol in active
            if policy.max_weight - weights[symbol] > epsilon
            and policy.sector_cap
            - sector_weights[sectors[symbol]]
            - increment * sector_scales[sectors[symbol]]
            > epsilon
        }
    weights = {
        symbol: value.quantize(Decimal("0.000000001"), rounding=ROUND_DOWN)
        for symbol, value in sorted(weights.items())
        if value > epsilon
    }
    notes = []
    cash = ONE - sum(weights.values(), ZERO)
    if cash > policy.cash_reserve + Decimal("0.00001"):
        notes.append(
            f"{cash:.1%} stays in cash because eligible stocks and position/sector limits constrain allocation. Limits were not relaxed."
        )
    if any(stock.sector == "Unknown" for stock in selected):
        notes.append(
            "Stocks without a sector share one Unknown bucket, subject to the same sector cap."
        )
    return weights, notes


def blend_sleeve_targets(results, shares, policy, current_weights, *, band):
    """Merge dated stock classes and apply the portfolio limits to combined proposals."""
    unit = Decimal(".000000001")
    proposals = defaultdict(Decimal)
    sources = defaultdict(dict)
    stocks = {}
    for sleeve, (ranked, _, targets, _, _) in results.items():
        stocks.update((stock.symbol, stock) for stock in ranked)
        for symbol, weight in targets.items():
            contribution = weight * shares[sleeve]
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
    ranked_desired = sorted(desired, key=lambda symbol: (-desired[symbol], symbol))
    selected = ranked_desired[: policy.positions]
    sectors = {symbol: stocks[symbol].sector for symbol in ranked_desired}
    if policy.positions <= MAX_PORTFOLIO_POSITIONS and len(selected) < len(desired):
        targets, _ = target_weights(
            [stocks[symbol] for symbol in ranked_desired], policy, weight_scales=desired
        )
    else:
        sector_weights = defaultdict(Decimal)
        targets = {}
        invested = ZERO
        budget = ONE - policy.cash_reserve
        for symbol in sorted(selected):
            sector = sectors[symbol]
            weight = min(
                desired[symbol],
                policy.max_weight,
                policy.sector_cap - sector_weights[sector],
                budget - invested,
            ).quantize(unit, rounding=ROUND_DOWN)
            if weight > ZERO:
                targets[symbol] = weight
                sector_weights[sector] += weight
                invested += weight
    targets, retained = retain_small_weights(
        targets, current_weights, sectors, policy, band=band
    )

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
