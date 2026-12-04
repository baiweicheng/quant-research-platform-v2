from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pytest
from aperture import backtest, calendar, periodic_income
from aperture import operating_efficiency as oe
from aperture.domain import (
    Bar,
    Dataset,
    ResearchError,
    backtest_policy,
    paper_strategy,
    strategy,
)
from aperture.operating_efficiency import (
    LIQUID_POOL,
    MAX_PER_SECTOR,
    STRATEGY_ID,
    OperatingEfficiencyVolatility,
    _operating_metrics,
    _retain_small_weights,
)


def _bars_grid(symbols, days):
    bars = {}
    for j, symbol in enumerate(symbols):
        rows = []
        price = 100.0
        for i, session in enumerate(days):
            step = 0.0005 * ((j % 5) + 1) + 0.001 * (((i + j) % 7) - 3)
            open_px = Decimal(str(round(price, 4)))
            price *= 1.0 + step + 0.0003 * ((j % 4) + 1)
            close_px = Decimal(str(round(price, 4)))
            high_px = max(open_px, close_px)
            low_px = min(open_px, close_px)
            rows.append(
                Bar(
                    symbol,
                    session,
                    open_px,
                    high_px,
                    low_px,
                    close_px,
                    100_000 * (j + 1),
                )
            )
        bars[symbol] = tuple(rows)
    return bars


def _synthetic_dataset(symbols, days, *, sectors=None, ciks=None, reports=None):
    all_symbols = ["SPY", *symbols]
    bars = _bars_grid(all_symbols, days)
    sectors = sectors or {s: f"Sector{i % 6}" for i, s in enumerate(symbols)}
    ciks = ciks or {s: f"{i + 1:010d}" for i, s in enumerate(symbols)}
    last_filed = days[-1] - timedelta(days=15)
    base_report = periodic_income.IncomeReport(
        last_filed,
        "0000000001-17-000001",
        "10-Q",
        date(2016, 12, 31),
        date(2016, 10, 1),
        date(2015, 10, 1),
        date(2015, 12, 31),
        "NetIncomeLoss",
        100.0,
        80.0,
        assets=1000.0,
        cash=200.0,
        revenue=500.0,
        prior_revenue=420.0,
    )
    annual = {
        s: [
            {
                "cik": ciks[s],
                "accession": "0000000001-17-000001",
                "filed": str(last_filed),
                "end": "2016-12-31",
                "available_at": calendar.available_time(
                    last_filed + timedelta(days=1)
                ).isoformat(),
                "net_income": "100",
                "net_income_tag": "NetIncomeLoss",
                "previous_net_income": "80",
                "previous_end": "2015-12-31",
            }
        ]
        for s in symbols
    }
    periodic = reports or {
        cik: [replace(base_report, accession=f"{cik[:8]}-17-000001")]
        for cik in set(ciks.values())
    }
    return Dataset(
        "test",
        "Test",
        "imported",
        1,
        bars,
        sectors,
        "test",
        "digest",
        annual_income=annual,
        periodic_income=periodic,
        metadata={
            "fundamentals": {"observation_ids": ["obs-1"]},
        },
    )


def test_normalize_extracts_balance_sheet_cash_and_revenue_synonyms():
    acc = "0000000001-17-000010"
    base = {"accn": acc, "form": "10-Q", "filed": "2017-05-02"}
    company = {
        "cik": 1,
        "facts": {
            "us-gaap": {
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            dict(base, start="2017-01-01", end="2017-03-31", val=120),
                            dict(base, start="2016-01-01", end="2016-03-31", val=100),
                        ]
                    }
                },
                "Assets": {"units": {"USD": [dict(base, end="2017-03-31", val=1000)]}},
                "CashAndDueFromBanks": {
                    "units": {"USD": [dict(base, end="2017-03-31", val=150)]}
                },
                "InterestIncomeExpenseNet": {
                    "units": {
                        "USD": [
                            dict(base, start="2017-01-01", end="2017-03-31", val=300),
                            dict(base, start="2016-01-01", end="2016-03-31", val=250),
                        ]
                    }
                },
                "NoninterestIncome": {
                    "units": {
                        "USD": [
                            dict(base, start="2017-01-01", end="2017-03-31", val=100),
                            dict(base, start="2016-01-01", end="2016-03-31", val=90),
                        ]
                    }
                },
            }
        },
    }
    (report,) = periodic_income.normalize(company)
    assert report.assets == 1000.0
    assert report.cash == 150.0
    assert report.revenue == 400.0
    assert report.prior_revenue == 340.0
    metrics = _operating_metrics(report)
    assert metrics is not None
    turnover, cash_a, rev_g = metrics
    assert turnover == pytest.approx((400.0 * 365.0 / 90.0) / 1000.0)
    assert cash_a == pytest.approx(0.15)
    assert rev_g == pytest.approx((400.0 - 340.0) / 400.0)

    # Ambiguous asset values in the same filing are rejected cleanly rather than guessed.
    company["facts"]["us-gaap"]["Assets"]["units"]["USD"].append(
        dict(base, end="2017-03-31", val=1100)
    )
    (ambiguous,) = periodic_income.normalize(company)
    assert ambiguous.assets is None
    assert _operating_metrics(ambiguous) is None


def test_normalize_extracts_goods_plus_services_and_rejects_future_dated_instant():
    acc = "0000000002-17-000020"
    base = {"accn": acc, "form": "10-K", "filed": "2017-02-24"}
    company = {
        "cik": 2,
        "facts": {
            "us-gaap": {
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            dict(base, start="2016-01-01", end="2016-12-31", val=500),
                            dict(base, start="2015-01-01", end="2015-12-31", val=450),
                        ]
                    }
                },
                "Assets": {
                    "units": {
                        "USD": [
                            dict(base, end="2016-12-31", val=2000),
                            dict(base, end="2017-03-31", val=2500),
                        ]
                    }
                },
                "Cash": {"units": {"USD": [dict(base, end="2016-12-31", val=300)]}},
                "SalesRevenueGoodsNet": {
                    "units": {
                        "USD": [
                            dict(base, start="2016-01-01", end="2016-12-31", val=1000),
                            dict(base, start="2015-01-01", end="2015-12-31", val=900),
                        ]
                    }
                },
                "SalesRevenueServicesNet": {
                    "units": {
                        "USD": [
                            dict(base, start="2016-01-01", end="2016-12-31", val=400),
                            dict(base, start="2015-01-01", end="2015-12-31", val=350),
                        ]
                    }
                },
            }
        },
    }
    (report,) = periodic_income.normalize(company)
    assert report.assets == 2000.0
    assert report.cash == 300.0
    assert report.revenue == 1400.0
    assert report.prior_revenue == 1250.0


def test_revenue_uses_the_same_total_concept_and_complete_fallbacks():
    start, end = date(2019, 1, 1), date(2019, 9, 30)
    prior_start, prior_end = start.replace(year=2018), end.replace(year=2018)
    report = periodic_income.IncomeReport(
        date(2019, 11, 5), "19-000232", "10-Q", end, start, prior_start, prior_end
    )
    net_tag = "RevenuesNetOfInterestExpense"
    facts = {
        (net_tag, start, end): {87296},
        (net_tag, prior_start, prior_end): {82920},
        ("OperatingLeasesIncomeStatementLeaseRevenue", prior_start, prior_end): {3316},
        ("RevenueFromContractWithCustomerExcludingAssessedTax", start, end): {90000},
    }
    assert periodic_income._revenue_pair(report, facts) == (87296, 82920, net_tag)
    del facts[net_tag, prior_start, prior_end]
    assert periodic_income._revenue_pair(report, facts) == (None, None, None)
    facts.update(
        {
            ("InterestIncomeExpenseNet", start, end): {43079},
            ("InterestIncomeExpenseNet", prior_start, prior_end): {40705},
            ("NoninterestIncome", start, end): {44217},
        }
    )
    assert periodic_income._revenue_pair(report, facts) == (None, None, None)
    facts["NoninterestIncome", prior_start, prior_end] = {42215}
    assert periodic_income._revenue_pair(report, facts) == (
        87296,
        82920,
        "InterestIncomeExpenseNet + NoninterestIncome",
    )
    assert periodic_income._revenue_pair(
        report,
        {
            ("Revenues", start, end): {11143},
            ("Revenues", prior_start, prior_end): {9185},
            ("RevenueFromContractWithCustomerExcludingAssessedTax", start, end): {
                16053
            },
        },
    ) == (11143, 9185, "Revenues")


def test_fundamental_scores_rank_across_sectors():
    days = calendar.sessions(date(2016, 1, 4), date(2017, 3, 10))
    symbols = ["A", "B", "C"]
    dataset = _synthetic_dataset(
        symbols, days, sectors={"A": "Sector 1", "B": "Sector 1", "C": "Sector 2"}
    )
    reports = {
        f"{i:010d}": [
            replace(
                dataset.periodic_income[f"{i:010d}"][0],
                cash=cash,
                revenue=revenue,
                prior_revenue=100.0,
            )
        ]
        for i, (cash, revenue) in enumerate(
            [(300.0, 300.0), (200.0, 200.0), (100.0, 100.0)], start=1
        )
    }
    model = OperatingEfficiencyVolatility(replace(dataset, periodic_income=reports))
    ranked, _, _, _, _ = model.decision(days[-3], backtest_policy("higher"))
    scores = {stock.symbol: stock.components["fundamental_pillar"] for stock in ranked}
    assert scores == pytest.approx({"A": 1.0, "B": 2 / 3, "C": 1 / 3})


def test_rebalance_band():
    starts = {
        "A": Decimal(".048"),
        "B": Decimal(".002"),
        "C": Decimal(".049"),
        "D": Decimal(".001"),
    }
    close = {
        "A": Decimal(".049"),
        "B": Decimal(".001"),
        "C": Decimal(".051"),
        "D": Decimal(".003"),
    }
    labels = {"A": "X", "B": "X", "C": "Y", "D": "Z"}
    policy = replace(
        backtest_policy("higher"),
        cash_reserve=Decimal(".90"),
        sector_cap=Decimal(".05"),
    )
    targets, retained = _retain_small_weights(starts, close, labels, policy)
    assert targets == {**starts, "B": Decimal(".001")}
    assert retained == 1
    targets, retained = _retain_small_weights(
        starts, close, labels, replace(policy, cash_reserve=Decimal(".80"))
    )
    assert targets == {**starts, "B": Decimal(".001"), "D": Decimal(".003")}
    assert retained == 2


def test_operating_efficiency_respects_caps_multiclass_dedup_and_cutoff(monkeypatch):
    days = calendar.sessions(date(2016, 1, 4), date(2017, 3, 10))
    decision = days[-3]
    # 75 symbols, two share classes share CIK 0000000001 and only S00/S01 share sectors within MAX_PER_SECTOR
    symbols = [f"S{i:02d}" for i in range(LIQUID_POOL + 5)]
    ciks = {
        s: (f"{1:010d}" if s in ("S00", "S01") else f"{i + 10:010d}")
        for i, s in enumerate(symbols)
    }
    sectors = {s: f"Sec{i % 6}" for i, s in enumerate(symbols)}
    ds = _synthetic_dataset(symbols, days, sectors=sectors, ciks=ciks)
    model = OperatingEfficiencyVolatility(ds)
    policy = backtest_policy("higher")
    original = oe._select_diversified

    def verify_beta(residual, *args):
        end = model.dates[decision] + 1
        spy = model.returns[end - 126 : end, model.index["SPY"]]
        source = model.returns[end - 126 : end] - 0.98 * spy[:, None]
        assert all(
            np.any(np.all(np.isclose(source, r[:, None]), axis=0)) for r in residual.T
        )
        return original(residual, *args)

    monkeypatch.setattr(oe, "_select_diversified", verify_beta)

    ranked, _excluded, targets, _, audit = model.decision(decision, policy)
    assert len(targets) == policy.positions
    assert len(ranked) == policy.positions
    assert len(model.decision(decision, replace(policy, positions=40))[0]) == 25
    assert "SPY" not in targets
    assert not ({"S00", "S01"} <= set(targets))
    assert max(targets.values()) <= policy.max_weight
    assert sum(targets.values()) <= Decimal(1) - policy.cash_reserve
    for sec in set(sectors.values()):
        count = sum(1 for sym in targets if sectors[sym] == sec)
        assert count <= MAX_PER_SECTOR
    assert audit["factors"]["operating_efficiency"] == {
        "positive": len(symbols),
        "nonpositive": 0,
        "unavailable": 0,
    }
    comp = ranked[0].components
    for key in (
        "asset_turnover",
        "cash_to_assets",
        "revenue_growth",
        "volatility_compression",
        "kaufman_efficiency_ratio",
        "intraday_minus_overnight",
        "median_dollar_volume",
        "volatility_63",
    ):
        assert key in comp

    # Missing revenue excludes stock cleanly from usable set.
    bad_sym = symbols[-1]
    bad_cik = ciks[bad_sym]
    bad_report = replace(ds.periodic_income[bad_cik][0], revenue=None)
    without_rev = OperatingEfficiencyVolatility(
        replace(ds, periodic_income={**ds.periodic_income, bad_cik: [bad_report]})
    )
    ranked2, excluded2, targets2, _, audit2 = without_rev.decision(decision, policy)
    assert bad_sym not in targets2
    assert any(row["symbol"] == bad_sym for row in excluded2)
    assert audit2["factors"]["operating_efficiency"]["unavailable"] == 1
    assert ranked2

    # Price bar becoming available in the future cannot be used on decision day.
    picked = ranked[0].symbol
    future = calendar.available_time(decision) + timedelta(minutes=1)
    late = replace(ds.bars[picked][-4], available_at=future)
    late_ds = replace(
        ds,
        bars={
            **ds.bars,
            picked: (*ds.bars[picked][:-4], late, *ds.bars[picked][-3:]),
        },
    )
    assert (
        picked
        not in OperatingEfficiencyVolatility(late_ds).decision(decision, policy)[2]
    )

    # Filing filed on the decision day itself is not yet available at decision close.
    filed_today = replace(ds.periodic_income[ciks[picked]][0], filed=decision)
    today_ds = replace(
        ds, periodic_income={**ds.periodic_income, ciks[picked]: [filed_today]}
    )
    assert (
        picked
        not in OperatingEfficiencyVolatility(today_ds).decision(decision, policy)[2]
    )


def test_quiet_spy_does_not_scale_down_target_exposure():
    days = calendar.sessions(date(2016, 1, 4), date(2017, 3, 10))
    ds = _synthetic_dataset([f"S{i:02d}" for i in range(36)], days)
    model = OperatingEfficiencyVolatility(ds)
    model.returns[:, model.index["SPY"]] *= 0.001
    policy = backtest_policy("higher")
    _, _, targets, _, audit = model.decision(days[-3], policy)
    assert sum(targets.values()) == pytest.approx(
        Decimal(1) - policy.cash_reserve, abs=Decimal(".000000025")
    )
    assert "volatility_budget" not in audit
    assert audit["retained_weights"] == 0


def test_operating_efficiency_engine_remains_reproducible_after_archival():
    days = calendar.sessions(date(2016, 1, 4), date(2017, 2, 10))
    symbols = [f"T{i:02d}" for i in range(30)]
    ds = _synthetic_dataset(symbols, days)
    recipe = strategy(STRATEGY_ID)
    assert not recipe.get("research_only")
    assert recipe["requires_periodic_income"] is True
    assert recipe["calendar_year_comparison"] is True
    with pytest.raises(ResearchError, match="is archived"):
        paper_strategy(STRATEGY_ID)

    res = backtest.run(
        ds,
        STRATEGY_ID,
        days[252],
        days[-1],
        Decimal(100_000),
        backtest_policy("higher"),
        dividend_model="ex_date",
        coverage_mode="strict",
    )
    assert res["strategy"]["id"] == STRATEGY_ID
    assert res["decisions"]
    assert res["calendar_year_returns"]
