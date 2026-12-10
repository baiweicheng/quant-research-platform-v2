"""Sector Peer Catch-up contracts using fictional prices and dated evidence."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from aperture import calendar, dated_sectors
from aperture.api import create_app
from aperture.backtest import run
from aperture.domain import (
    ARCHIVED_STRATEGIES,
    Bar,
    Dataset,
    ResearchError,
    backtest_policy,
    paper_strategy,
    strategy,
)
from aperture.periodic_income import research_dataset
from aperture.sector_peer_catchup import Peer, SectorPeerCatchup
from aperture.worker import process_one
from fastapi.testclient import TestClient

ID = "sector_peer_catchup"
HEADER = {"X-Aperture-Client": "1"}


def fixture(end=date(2023, 12, 29), kind="synthetic"):
    sessions = calendar.sessions(date(2023, 1, 3), end)
    stocks = ("AAA", "BBB", "CCC", "DDD")
    bars = {}
    for j, symbol in enumerate(("SPY", *stocks)):
        rows = []
        for i, day in enumerate(sessions, 1):
            price = Decimal(100) + Decimal(i * (j + 1)) / 100
            rows.append(Bar(symbol, day, price, price, price, price, 100_000))
        bars[symbol] = tuple(rows)
    return Dataset(
        "fictional",
        "Fictional test prices",
        kind,
        1,
        bars,
        {s: "Industrials" for s in stocks},
        "Synthetic evidence",
        "fictional-digest",
        metadata={
            "membership": {
                "kind": "historical",
                "coverage_start": sessions[0].isoformat(),
                "coverage_end": end.isoformat(),
                "rosters": [
                    {"effective": sessions[0].isoformat(), "symbols": list(stocks)}
                ],
                "additional_symbols": [],
            }
        },
    )


def test_sector_score_excludes_the_stock_and_caps_a_large_lag():
    group = [
        Peer("AAA", "Energy", "10", -0.08, 1000),
        Peer("BBB", "Energy", "11", 0.02, 1000),
        Peer("CCC", "Energy", "12", 0.06, 1000),
    ]
    laggard, *leaders = SectorPeerCatchup.rank_sector(group)
    assert laggard.symbol == "AAA"
    assert laggard.components["peer_excess_log_return"] == pytest.approx(0.04)
    assert laggard.score == pytest.approx(0.04**2)
    assert all(x.score == 0 for x in leaders)
    (lone,) = SectorPeerCatchup.rank_sector([group[0]])
    assert lone.score == 0 and lone.components["peer_excess_log_return"] is None


def test_archived_recipe_retains_its_research_definition():
    recipe = strategy(ID)
    assert recipe["version"] == "1.0.0" and recipe["frequency"] == "weekly"
    assert recipe["validation_inputs"] == {
        "cost_profile": "higher",
        "coverage_mode": "strict",
        "dividend_model": "ex_date",
    }
    with pytest.raises(ResearchError, match="is archived"):
        paper_strategy(ID)


def test_dated_labels_use_only_revisions_visible_at_the_close():
    day = date(2023, 3, 1)
    cutoff = calendar.available_time(day)
    rows = (
        {
            "timestamp": (cutoff - timedelta(hours=2)).isoformat(),
            "rows": {"AAA": ["Energy", "10"]},
        },
        {
            "timestamp": (cutoff + timedelta(minutes=1)).isoformat(),
            "rows": {"AAA": ["Utilities", "10"], "BBB": ["Energy", "20"]},
        },
    )
    timeline = dated_sectors.SectorTimeline(rows)
    assert timeline.at(cutoff) == {"AAA": ("Energy", "10")}
    assert timeline.at(cutoff + timedelta(days=1)) == {
        "AAA": ("Utilities", "10"),
        "BBB": ("Energy", "20"),
    }


def test_cadence_and_duplicate_share_classes():
    dataset = fixture()
    strategy_model = SectorPeerCatchup(dataset)
    strategy_model.labels = lambda _: {
        "AAA": ("Industrials", "10"),
        "BBB": ("Industrials", "10"),
        "CCC": ("Industrials", "20"),
        "DDD": ("Industrials", "30"),
    }
    policy = backtest_policy("higher")
    picks, _, weights, _, notes = strategy_model.decision(date(2023, 9, 8), policy, {})
    assert len(picks) == len(weights) == notes["tradable_issuers"] == 3
    assert "BBB" in weights and "AAA" not in weights
    day = next(
        day
        for day in calendar.sessions(date(2023, 9, 11), date(2023, 9, 22))
        if ((day - date(2017, 1, 2)).days // 7) % 4
    )
    _, _, retained, _, audit = strategy_model.decision(day, policy, weights)
    assert audit["retained_selection"] and retained == weights


def test_actual_research_engine_can_backtest_fictional_prices_through_2023():
    result = run(
        fixture(),
        ID,
        date(2023, 9, 1),
        date(2023, 12, 29),
        Decimal(100_000),
        backtest_policy("higher"),
        dividend_model="ex_date",
    )
    assert result["strategy"]["id"] == ID
    assert result["trades"] and result["benchmark_trades"]
    assert all(len(x["targets"]) <= 20 for x in result["decisions"])
    assert all(
        x["execute_session"]
        == str(calendar.next_session(date.fromisoformat(x["session"])))
        for x in result["decisions"]
    )


def fake_wikitext(split_heading=False):
    rows = [
        '{| class="wikitable"',
        "! Symbol !! Security !! GICS Sector !! GICS Sub-Industry !! Headquarters !! Date added !! CIK",
    ]
    if split_heading:
        rows[1] = (
            "![[Ticker symbol|Symbol]]\n! Security !! GICS Sector !! GICS Sub-Industry !! Headquarters !! Date added !! [[Central Index Key|CIK]]"
        )
    for i in range(500):
        rows.extend(
            (
                "|-",
                f"| A{i} || Fictional issuer || Utilities || Utility || Place || 2000 || {1000 + i}",
            )
        )
    rows.append("|}")
    return "\n".join(rows)


@pytest.mark.parametrize("split_heading", (False, True))
def test_revision_source_rejects_a_later_timestamp_and_parses_valid_columns(
    split_heading,
):
    cutoff = calendar.available_time(date(2023, 12, 29))
    timestamp = cutoff - timedelta(minutes=20)

    def mocked(request):
        assert request.url.params["rvstart"] == cutoff.isoformat()
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": [
                        {
                            "revisions": [
                                {
                                    "revid": 112,
                                    "timestamp": timestamp.isoformat(),
                                    "slots": {
                                        "main": {
                                            "content": fake_wikitext(split_heading)
                                        }
                                    },
                                }
                            ]
                        }
                    ]
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(mocked)) as client:
        record = dated_sectors.revision(client, cutoff)
        assert record["rows"]["A15"] == ["Utilities", "1015"]
        assert len(record["rows"]) == 500
        timestamp = cutoff + timedelta(minutes=1)
        with pytest.raises(ResearchError, match="could not be retrieved"):
            dated_sectors.revision(client, cutoff)


@pytest.mark.parametrize(
    ("retry_after", "expected_wait"),
    [("32", 32), (None, 5), ("Sat, 30 Nov 2024 00:00:32 GMT", 32)],
)
def test_revision_retries_the_same_cutoff_after_wikimedia_throttles(
    monkeypatch, retry_after, expected_wait
):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2024, 11, 30, tzinfo=UTC).astimezone(tz)

    cutoff = calendar.available_time(date(2024, 11, 29))
    stamp = (cutoff - timedelta(days=2)).isoformat()
    waits = []
    sleeps = []
    requests = []
    monkeypatch.setattr(dated_sectors.time, "sleep", sleeps.append)
    monkeypatch.setattr(dated_sectors, "datetime", FixedClock)

    def mocked(request):
        requests.append(request.url)
        if len(requests) == 1:
            headers = {"Retry-After": retry_after} if retry_after else {}
            return httpx.Response(429, headers=headers)
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": [
                        {
                            "revisions": [
                                {
                                    "revid": 1259811770,
                                    "timestamp": stamp,
                                    "slots": {"main": {"content": fake_wikitext()}},
                                }
                            ]
                        }
                    ]
                }
            },
        )

    with httpx.Client(transport=httpx.MockTransport(mocked)) as client:
        record = dated_sectors.revision(client, cutoff, waits.append)
    assert record["timestamp"] == stamp
    assert len(requests) == 2 and requests[0] == requests[1]
    assert sleeps == waits == [expected_wait]


def test_revision_reports_a_cooldown_longer_than_the_wait_budget(monkeypatch):
    requests = []
    sleeps = []
    monkeypatch.setattr(dated_sectors.time, "sleep", sleeps.append)

    def mocked(request):
        requests.append(request.url)
        return httpx.Response(503, headers={"Retry-After": "120"})

    with (
        httpx.Client(transport=httpx.MockTransport(mocked)) as client,
        pytest.raises(ResearchError, match=r"HTTP 503.*resume"),
    ):
        dated_sectors.revision(client, calendar.available_time(date(2024, 11, 29)))
    assert len(requests) == 1 and not sleeps


def test_later_dated_sources_are_user_attached_and_pinned(tmp_path, monkeypatch):
    # Calendar dates exercise the boundary; all prices and issuers are invented.
    app = create_app(tmp_path / "isolated.sqlite", None)
    base = replace(
        fixture(date(2024, 1, 9), kind="imported"), sectors={"AAA": "Energy"}
    )
    app.state.store.save_dataset(base, b"fictional; no historical prices", [])
    captured = calendar.available_time(date(2024, 1, 8)).isoformat()
    monkeypatch.setattr(
        dated_sectors,
        "revision",
        lambda *args: {
            "revid": 1,
            "timestamp": captured,
            "rows": {"AAA": ["Utilities", "100"]},
        },
    )
    client = TestClient(app, headers=HEADER)
    request = {
        "strategy_id": ID,
        "dataset_id": base.id,
        "start": "2023-12-28",
        "end": "2024-01-09",
        "cost_profile": "higher",
        "dividend_model": "ex_date",
        "coverage_mode": "strict",
    }
    archived = client.post("/api/tasks/backtest", json=request)
    assert archived.status_code == 422 and "is archived" in archived.text
    monkeypatch.setattr(
        "aperture.domain.ARCHIVED_STRATEGIES", ARCHIVED_STRATEGIES - {ID}
    )
    rejected = client.post("/api/tasks/backtest", json=request)
    assert rejected.status_code == 422 and dated_sectors.NEEDS_HISTORY in rejected.text
    job = client.post(f"/api/datasets/{base.id}/dated-sectors", json={})
    assert job.status_code == 202
    assert process_one(app.state.store)
    [attached, original] = app.state.store.datasets()
    assert (
        original["id"] == base.id and dated_sectors.PROVIDER not in original["metadata"]
    )
    data = research_dataset(app.state.store, attached["id"], strategy(ID))
    dated_sectors.require_inputs(data, date(2024, 1, 9))
    assert data.dated_sector_history[0]["timestamp"] == captured
    assert data.digest != base.digest and data.bars == base.bars
    assert data.sectors == base.sectors
    accepted = client.post(
        "/api/tasks/backtest", json={**request, "dataset_id": data.id}
    )
    assert accepted.status_code == 202
    # The test queues a fictional later request to check validation; it does not run it.
