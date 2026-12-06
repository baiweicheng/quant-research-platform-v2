from dataclasses import replace
from decimal import Decimal

import pytest
from aperture.domain import Policy, RankedStock, ResearchError, paper_strategy, strategy
from aperture.liquidity_payout_balance import STRATEGY_ID, _blend_targets


def sleeve(*rows):
    stocks = [
        RankedStock(symbol, 0, sector, {"cik": cik}) for symbol, cik, sector, _ in rows
    ]
    targets = {symbol: Decimal(weight) for symbol, _, _, weight in rows}
    return stocks, [], targets, [], {}


def test_equal_sleeves_merge_issuer_and_keep_small_existing_weight():
    results = {
        "liquidity": sleeve(("AAA", "42", "Technology", ".04")),
        "payout": sleeve(
            ("AAB", "0000000042", "Technology", ".05"),
            ("BBB", "43", "Industrial", ".04"),
        ),
    }
    scores, targets, retained = _blend_targets(
        results, Policy(positions=75), {"BBB": Decimal(".0210"), "AAA": Decimal(".04")}
    )
    assert targets == {"AAB": Decimal(".045"), "BBB": Decimal(".021")}
    assert retained == 1
    assert scores[0].components["sleeve_contributions"] == {
        "AAA": {"liquidity": "0.020"},
        "AAB": {"payout": "0.025"},
    }


def test_aggregate_caps_apply_to_merged_sectors_and_retention():
    results = {
        "liquidity": sleeve(("AAA", "42", "Technology", ".04")),
        "payout": sleeve(("BBB", "43", "Technology", ".02")),
    }
    policy = replace(Policy(), positions=75, sector_cap=Decimal(".025"))
    _, targets, retained = _blend_targets(results, policy, {"BBB": Decimal(".006")})
    assert targets == {"AAA": Decimal(".020"), "BBB": Decimal(".005")}
    assert retained == 0


def test_current_recipe_is_available_for_research_only():
    recipe = strategy(STRATEGY_ID)
    assert recipe["version"] == "1.1.0"
    assert recipe["validation_inputs"] == {
        "cost_profile": "higher",
        "coverage_mode": "strict",
        "dividend_model": "ex_date",
    }
    with pytest.raises(ResearchError, match="research only"):
        paper_strategy(STRATEGY_ID)


def test_capped_blend_redistributes_and_can_select_an_unsaturated_sector():
    results = {
        "liquidity": sleeve(
            ("AAA", "42", "Technology", ".10"),
            ("BBB", "43", "Technology", ".09"),
        ),
        "payout": sleeve(("CCC", "44", "Industrial", ".05")),
    }
    policy = Policy(positions=2, max_weight=Decimal(".55"), sector_cap=Decimal(".55"))
    _, targets, _ = _blend_targets(results, policy, {})
    assert targets == {"AAA": Decimal(".55"), "CCC": Decimal(".43")}
