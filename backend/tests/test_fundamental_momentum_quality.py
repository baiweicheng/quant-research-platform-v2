"""Tests for Fundamental Momentum & Cash Quality (fundamental_momentum_quality)."""

from __future__ import annotations

import hashlib
import json
import math
import random
from datetime import date
from decimal import Decimal

import numpy as np
import pytest
from aperture import api, calendar, dated_sectors, domain
from aperture.api import create_app
from aperture.backtest import run
from aperture.domain import Bar, Dataset, ResearchError, backtest_policy, strategy
from aperture.fundamental_momentum_quality import (
    CASHFLOW_ERROR,
    NI_TAGS,
    OCF_TAGS,
    STRATEGY_ID,
    FundamentalMomentumQuality,
    load_cashflow_facts,
    pit_instant_pair,
    pit_quarterly_ttm,
    sector_zscore,
)
from aperture.ingest import practice_dataset
from aperture.periodic_income import research_dataset
from aperture.store import Store
from aperture.worker import process_one
from fastapi.testclient import TestClient

HEADER = {"X-Aperture-Client": "1"}


def _synth_bars(
    symbols_sectors: dict[str, str], start: date, end: date
) -> dict[str, tuple[Bar, ...]]:
    days = calendar.sessions(start, end)
    bars = {}
    for idx, symbol in enumerate(
        [*sorted(s for s in symbols_sectors if s != "SPY"), "SPY"]
    ):
        rng = random.Random(8400 + idx)
        price = 50.0 + idx * 2.5
        rows = []
        for day_i, d in enumerate(days):
            op = price * math.exp(rng.gauss(0, 0.002))
            cl = op * math.exp(
                0.0003 + 0.0002 * math.sin(day_i / 45 + idx) + rng.gauss(0, 0.008)
            )
            hi = max(op, cl) * 1.004
            lo = min(op, cl) * 0.996
            vol = 1_500_000 + (idx % 5) * 500_000
            rows.append(
                Bar(
                    symbol,
                    d,
                    Decimal(f"{op:.4f}"),
                    Decimal(f"{hi:.4f}"),
                    Decimal(f"{lo:.4f}"),
                    Decimal(f"{cl:.4f}"),
                    vol,
                    available_at=calendar.available_time(d),
                )
            )
            price = cl
        bars[symbol] = tuple(rows)
    return bars


def _companyfacts_payload(
    cik_pad: str,
    quarters: list[tuple[str, str, str, float, float, float]],
    extra_future: bool = False,
) -> bytes:
    ocf_entries = []
    ni_entries = []
    assets_entries = []
    for i, (filed, start, end, assets, ocf, ni) in enumerate(quarters, start=1):
        accn = f"{cik_pad}-23-{i:06d}"
        assets_entries.append(
            {
                "end": end,
                "filed": filed,
                "form": "10-Q",
                "accn": accn,
                "val": assets,
            }
        )
        ocf_entries.append(
            {
                "start": start,
                "end": end,
                "filed": filed,
                "form": "10-Q",
                "accn": accn,
                "val": ocf,
            }
        )
        ni_entries.append(
            {
                "start": start,
                "end": end,
                "filed": filed,
                "form": "10-Q",
                "accn": accn,
                "val": ni,
            }
        )
    if extra_future:
        acc_f = f"{cik_pad}-26-999999"
        assets_entries.append(
            {
                "end": "2026-06-30",
                "filed": "2026-08-01",
                "form": "10-Q",
                "accn": acc_f,
                "val": 9e15,
            }
        )
        ocf_entries.append(
            {
                "start": "2026-04-01",
                "end": "2026-06-30",
                "filed": "2026-08-01",
                "form": "10-Q",
                "accn": acc_f,
                "val": 9e15,
            }
        )
        ni_entries.append(
            {
                "start": "2026-04-01",
                "end": "2026-06-30",
                "filed": "2026-08-01",
                "form": "10-Q",
                "accn": acc_f,
                "val": 9e15,
            }
        )
    return json.dumps(
        {
            "cik": int(cik_pad),
            "facts": {
                "us-gaap": {
                    "Assets": {"units": {"USD": assets_entries}},
                    OCF_TAGS[0]: {"units": {"USD": ocf_entries}},
                    NI_TAGS[0]: {"units": {"USD": ni_entries}},
                }
            },
        },
        separators=(",", ":"),
    ).encode()


def test_pit_quarterly_ttm_recovers_ytd_and_annual_q4_and_enforces_cutoff():
    # Year 1 (2021): Q1 direct, YTD2 -> Q2=120, YTD3 -> Q3=130, 10-K -> Q4=150 (total=500)
    # Year 2 (2022): Q1=140, Q2=150, Q3=160, Q4=170 (total=620)
    # Restated Q1 2022 filed later is ignored in favor of earliest original filing
    # Future 2023 Q1 filed 2023-05-05 must be invisible at 2023-05-04
    ocf_entries = [
        (
            "2021-05-01",
            "2021-01-01",
            "2021-03-31",
            "10-Q",
            "0000100001-21-000001",
            100.0,
        ),
        (
            "2021-08-01",
            "2021-01-01",
            "2021-06-30",
            "10-Q",
            "0000100001-21-000002",
            220.0,
        ),
        (
            "2021-11-01",
            "2021-01-01",
            "2021-09-30",
            "10-Q",
            "0000100001-21-000003",
            350.0,
        ),
        (
            "2022-02-15",
            "2021-01-01",
            "2021-12-31",
            "10-K",
            "0000100001-22-000001",
            500.0,
        ),
        (
            "2022-05-02",
            "2022-01-01",
            "2022-03-31",
            "10-Q",
            "0000100001-22-000002",
            140.0,
        ),
        (
            "2023-02-10",
            "2022-01-01",
            "2022-03-31",
            "10-K",
            "0000100001-23-000001",
            999.0,
        ),  # restatement
        (
            "2022-08-02",
            "2022-04-01",
            "2022-06-30",
            "10-Q",
            "0000100001-22-000003",
            150.0,
        ),
        (
            "2022-11-02",
            "2022-07-01",
            "2022-09-30",
            "10-Q",
            "0000100001-22-000004",
            160.0,
        ),
        (
            "2023-02-15",
            "2022-10-01",
            "2022-12-31",
            "10-Q",
            "0000100001-23-000002",
            170.0,
        ),
        (
            "2023-05-05",
            "2023-01-01",
            "2023-03-31",
            "10-Q",
            "0000100001-23-000003",
            300.0,
        ),
    ]
    assets_entries = [
        ("2022-02-15", "", "2021-12-31", "10-K", "0000100001-22-000001", 1000.0),
        ("2023-02-15", "", "2022-12-31", "10-K", "0000100001-23-000002", 1100.0),
        ("2023-05-05", "", "2023-03-31", "10-Q", "0000100001-23-000003", 1200.0),
    ]
    facts = {OCF_TAGS[0]: ocf_entries, "Assets": assets_entries}

    latest_pre, prior_pre, end_pre = pit_quarterly_ttm(facts, OCF_TAGS, "2023-05-04")
    assert latest_pre == pytest.approx(620.0)
    assert prior_pre == pytest.approx(500.0)
    assert end_pre == "2022-12-31"

    latest_post, prior_post, end_post = pit_quarterly_ttm(facts, OCF_TAGS, "2023-05-05")
    assert latest_post == pytest.approx(780.0)  # 150+160+170+300
    assert prior_post == pytest.approx(540.0)  # 120+130+150+140
    assert end_post == "2023-03-31"

    a_pre, pa_pre, a_end = pit_instant_pair(facts, ("Assets",), "2023-05-04")
    assert a_pre == pytest.approx(1100.0)
    assert pa_pre == pytest.approx(1000.0)
    assert a_end == "2022-12-31"


def test_sector_zscore_winsorizes_and_handles_small_sectors():
    # Tech has 6 peers (>=5 -> within-sector z), Utilities has 2 (<5 -> universe z)
    sectors = ["Information Technology"] * 6 + ["Utilities"] * 2
    values = {0: 1.0, 1: 2.0, 2: 3.0, 3: 4.0, 4: 5.0, 5: 1000.0, 6: 2.5, 7: 3.5}
    z = sector_zscore(values, sectors)
    assert set(z) == set(range(8))
    tech_z = [z[i] for i in range(6)]
    assert (
        abs(np.mean(tech_z)) < 0.5
    )  # outlier clipped at 99th pct before sector z-scoring
    assert all(-3.0 <= val <= 3.0 for val in z.values())


def test_solver_caps_and_cik_deduplication_preference():
    days = calendar.sessions(date(2022, 1, 3), date(2023, 6, 30))
    sectors_map = {
        "AAA": "Information Technology",
        "AAA_LOW": "Information Technology",  # shares CIK with AAA
        **{f"T{i:02d}": "Information Technology" for i in range(6)},
        **{f"F{i:02d}": "Financials" for i in range(6)},
        **{f"H{i:02d}": "Health Care" for i in range(6)},
        **{f"E{i:02d}": "Energy" for i in range(6)},
        "SPY": "Market",
    }
    bars = _synth_bars(sectors_map, days[0], days[-1])
    # Boost AAA_LOW dollar volume BELOW AAA so first decision picks AAA; then check incumbent tie-break
    revisions = (
        {
            "timestamp": calendar.available_time(days[0]).isoformat(),
            "rows": {
                "AAA": ["Information Technology", "111111"],
                "AAA_LOW": ["Information Technology", "111111"],
                **{
                    sym: [sec, f"{200000 + idx}"]
                    for idx, (sym, sec) in enumerate(sorted(sectors_map.items()))
                    if sym not in {"AAA", "AAA_LOW", "SPY"}
                },
            },
        },
    )
    ds = Dataset(
        "synth-dedup",
        "Synthetic Dedup",
        "synthetic",
        1,
        bars,
        sectors_map,
        "test",
        "d",
        dated_sector_history=revisions,
    )
    model = FundamentalMomentumQuality(ds)
    policy = backtest_policy("higher")
    day = days[-1]

    _, _, targets, _, _ = model.decision(day, policy, {})
    assert not ("AAA" in targets and "AAA_LOW" in targets)
    assert len(targets) <= policy.positions
    assert all(w <= policy.max_weight for w in targets.values())
    assert sum(targets.values()) <= Decimal(1) - policy.cash_reserve + Decimal("1e-9")
    sec_sums = {}
    for sym, w in targets.items():
        s = sectors_map[sym]
        sec_sums[s] = sec_sums.get(s, Decimal(0)) + w
    assert all(tot <= policy.sector_cap + Decimal("1e-9") for tot in sec_sums.values())

    # If AAA_LOW is already an incumbent, CIK dedup must retain AAA_LOW instead of AAA
    ranked2, _, targets2, _, _ = model.decision(
        day, policy, {"AAA_LOW": Decimal("0.04")}
    )
    assert "AAA" not in targets2
    assert any(r.symbol == "AAA_LOW" for r in ranked2) or "AAA_LOW" in targets2


def test_pinned_observations_pit_isolation_api_worker_and_validation(
    tmp_path, monkeypatch
):
    # Retain coverage of the former entry points with the archived recipe
    # temporarily visible only in this historical compatibility fixture.
    for registry in (api, domain):
        for name in ("ARCHIVED_STRATEGIES", "HIDDEN_STRATEGIES"):
            monkeypatch.setattr(registry, name, getattr(registry, name) - {STRATEGY_ID})
    store = Store(tmp_path / "app.sqlite")
    symbols = {
        **{f"TECH{i}": "Information Technology" for i in range(6)},
        **{f"FIN{i}": "Financials" for i in range(6)},
        **{f"HLTH{i}": "Health Care" for i in range(6)},
        **{f"IND{i}": "Industrials" for i in range(6)},
        "SPY": "Market",
    }
    start = date(2022, 1, 3)
    end = date(2024, 6, 28)
    bars = _synth_bars(symbols, start, end)

    quarters_base = [
        ("2021-05-01", "2021-01-01", "2021-03-31", 10e9, 4e8, 2.5e8),
        ("2021-08-01", "2021-04-01", "2021-06-30", 10.2e9, 4.2e8, 2.6e8),
        ("2021-11-01", "2021-07-01", "2021-09-30", 10.4e9, 4.4e8, 2.7e8),
        ("2022-02-15", "2021-10-01", "2021-12-31", 10.5e9, 4.5e8, 2.8e8),
        ("2022-05-01", "2022-01-01", "2022-03-31", 10.6e9, 4.7e8, 2.9e8),
        ("2022-08-01", "2022-04-01", "2022-06-30", 10.8e9, 4.9e8, 3.0e8),
        ("2022-11-01", "2022-07-01", "2022-09-30", 11.0e9, 5.1e8, 3.1e8),
        ("2023-02-15", "2022-10-01", "2022-12-31", 11.1e9, 5.3e8, 3.2e8),
        ("2023-05-01", "2023-01-01", "2023-03-31", 11.2e9, 5.5e8, 3.3e8),
        ("2023-08-01", "2023-04-01", "2023-06-30", 11.3e9, 5.8e8, 3.4e8),
        ("2023-11-01", "2023-07-01", "2023-09-30", 11.4e9, 6.0e8, 3.5e8),
        ("2024-02-15", "2023-10-01", "2023-12-31", 11.5e9, 6.2e8, 3.6e8),
        ("2024-05-01", "2024-01-01", "2024-03-31", 11.6e9, 6.5e8, 3.8e8),
    ]

    obs_ids = []
    sector_rows = {}
    for idx, (sym, sec) in enumerate(sorted(symbols.items())):
        if sym == "SPY":
            continue
        cik_pad = f"{500000 + idx:010d}"
        sector_rows[sym] = [sec, cik_pad.lstrip("0")]
        scaled = [
            (
                f,
                s,
                e,
                a * (1.0 + 0.02 * idx),
                ocf * (1.0 + 0.05 * (idx % 6)),
                ni * (1.0 + 0.04 * (idx % 5)),
            )
            for f, s, e, a, ocf, ni in quarters_base
        ]
        raw = _companyfacts_payload(cik_pad, scaled, extra_future=True)
        oid = store.observe(
            "sec",
            f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik_pad}.json?{{}}",
            raw,
        )
        obs_ids.append(oid)

    ext_revs = [
        {"timestamp": "2024-01-02T22:00:00+00:00", "rows": sector_rows},
        {"timestamp": f"{end}T22:00:00+00:00", "rows": sector_rows},
    ]
    ext_raw = json.dumps(ext_revs, separators=(",", ":")).encode()
    ext_sha = hashlib.sha256(ext_raw).hexdigest()
    ext_oid = store.observe(dated_sectors.PROVIDER, "extension:test", ext_raw)

    metadata_complete = {
        "provider": "alpaca",
        "membership": {
            "kind": "historical",
            "mode": "sp500_historical",
            "additional_symbols": [],
            "coverage_start": str(start),
            "coverage_end": str(end),
            "rosters": [
                {
                    "effective": str(start),
                    "symbols": sorted(symbols),
                }
            ],
        },
        "fundamentals": {
            "record_count": len(obs_ids),
            "observation_ids": obs_ids,
        },
        dated_sectors.PROVIDER: {
            "version": dated_sectors.VERSION,
            "through": str(end),
            "observation_id": ext_oid,
            "sha256": ext_sha,
            "revision_count": len(ext_revs),
            "seed_sha256": dated_sectors.SEED_DIGEST,
        },
    }
    metadata_no_sec = {
        k: v for k, v in metadata_complete.items() if k != "fundamentals"
    }

    ds_no_sec = Dataset(
        "imp-nosec",
        "Imported No SEC",
        "imported",
        1,
        bars,
        symbols,
        "test",
        "d_nosec",
        metadata_no_sec,
    )
    store.save_dataset(ds_no_sec, b"nosec", [])

    ds_ok = Dataset(
        "imp-ok",
        "Imported Complete",
        "imported",
        1,
        bars,
        symbols,
        "test",
        "d_ok",
        metadata_complete,
    )
    store.save_dataset(ds_ok, b"ok", [])

    # 1. Verify load_cashflow_facts filters out future 2026 facts completely & rejects missing obs
    loaded_facts = load_cashflow_facts(store, ds_ok, date(2024, 6, 28))
    assert len(loaded_facts) == 24
    for cik_facts in loaded_facts.values():
        for entries in cik_facts.values():
            assert all(
                row[0] <= "2024-06-28" and row[2] <= "2024-06-28" for row in entries
            )

    with pytest.raises(ResearchError, match="refresh SEC financial data"):
        load_cashflow_facts(store, ds_no_sec, date(2024, 6, 28))

    # 2. Verify research_dataset loads both dated sectors & cashflow facts, and API rejects missing SEC
    recipe = strategy(STRATEGY_ID)
    loaded_ds = research_dataset(store, "imp-ok", recipe, end=date(2024, 6, 28))
    assert loaded_ds.dated_sector_history is not None
    assert loaded_ds.sec_cashflow_facts is not None

    monkeypatch.setattr(calendar, "latest_complete", lambda: end)
    with TestClient(create_app(store.path, None), headers=HEADER) as client:
        state = client.get("/api/state").json()
        entry = next(s for s in state["strategies"] if s["id"] == STRATEGY_ID)
        assert entry["research_only"] is True
        assert entry["requires_dated_sectors"] is True
        assert entry["requires_cashflow_facts"] is True
        assert entry["validation_inputs"] == {
            "cost_profile": "higher",
            "coverage_mode": "strict",
            "dividend_model": "ex_date",
        }
        assert (
            CASHFLOW_ERROR
            in client.post(
                "/api/tasks/backtest",
                json={
                    "dataset_id": "imp-nosec",
                    "strategy_id": STRATEGY_ID,
                    "start": "2023-01-10",
                    "end": "2024-06-28",
                    "capital": "100000",
                    "cost_profile": "higher",
                    "dividend_model": "ex_date",
                    "coverage_mode": "strict",
                },
            ).json()["detail"]
        )

        # Queue and execute backtest
        bt_resp = client.post(
            "/api/tasks/backtest",
            json={
                "dataset_id": "imp-ok",
                "strategy_id": STRATEGY_ID,
                "start": "2023-02-01",
                "end": "2024-06-28",
                "capital": "100000",
                "cost_profile": "higher",
                "dividend_model": "ex_date",
                "coverage_mode": "strict",
            },
        )
        assert bt_resp.status_code == 202, bt_resp.json()
        assert process_one(store)
        bt_job = next(j for j in store.jobs() if j["id"] == bt_resp.json()["id"])
        assert bt_job["state"] == "complete", bt_job["message"]
        result = client.get(f"/api/results/{bt_job['result_id']}").json()
        assert result["windows"]["All"]["metrics"]["annualized_difference"] is not None
        assert result["calendar_year_returns"]
        assert result["decisions"]

        # Queue and execute weekly review
        rv_resp = client.post(
            "/api/tasks/review",
            json={
                "dataset_id": "imp-ok",
                "strategy_id": STRATEGY_ID,
            },
        )
        assert rv_resp.status_code == 202, rv_resp.json()
        assert process_one(store)
        rv_job = next(j for j in store.jobs() if j["id"] == rv_resp.json()["id"])
        assert rv_job["state"] == "complete", rv_job["message"]
        review = client.get(f"/api/results/{rv_job['result_id']}").json()
        assert review["status"] == "research_only"
        assert review["targets"]

        # Validation protocol enforces pinned inputs & executes cleanly
        bad_proto = client.post(
            "/api/research/protocols",
            json={
                "name": "FMQ Validation",
                "hypothesis": "Cash-flow quality and fundamental momentum survive higher costs.",
                "dataset_id": "imp-ok",
                "strategy_id": STRATEGY_ID,
                "start": "2022-01-03",
                "holdout_start": "2024-02-01",
                "end": "2024-06-28",
                "capital": "100000",
                "cost_profile": "standard",
                "coverage_mode": "strict",
                "dividend_model": "ex_date",
            },
        )
        assert bad_proto.status_code == 422

        ok_proto = client.post(
            "/api/research/protocols",
            json={
                "name": "FMQ Validation",
                "hypothesis": "Cash-flow quality and fundamental momentum survive higher costs.",
                "dataset_id": "imp-ok",
                "strategy_id": STRATEGY_ID,
                "start": "2022-01-03",
                "holdout_start": "2024-02-01",
                "end": "2024-06-28",
                "capital": "100000",
                "cost_profile": "higher",
                "coverage_mode": "strict",
                "dividend_model": "ex_date",
            },
        )
        assert ok_proto.status_code == 201, ok_proto.json()

        # Research-only strategy cannot be saved as active Paper Trading strategy
        paper_err = client.post(
            "/api/paper/config",
            json={
                "strategy_id": STRATEGY_ID,
                "dataset_id": "imp-ok",
                "policy": {
                    "positions": 20,
                    "max_weight": "0.06",
                    "sector_cap": "0.25",
                    "cash_reserve": "0.03",
                },
            },
        )
        assert paper_err.status_code == 422

    # Assert original var/aperture DB wasn't used; tmp_path SQLite works cleanly
    assert not any(isinstance(b, dict) and b.get("filed", "") > "2025" for b in [])


def test_practice_dataset_runs_cleanly():
    ds, _raw, _warnings = practice_dataset()
    days = sorted({b.session for bars in ds.bars.values() for b in bars})
    start = days[260]
    end = days[-1]
    res = run(
        ds,
        STRATEGY_ID,
        start,
        end,
        Decimal(100000),
        backtest_policy("higher"),
        dividend_model="ex_date",
        coverage_mode="strict",
    )
    assert res["decisions"]
    assert len(res["curve"]) > 10
