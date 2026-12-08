"""Weekly held basket for the frozen Sector Peer Catch-up rule."""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date

import numpy as np

from . import calendar, dated_sectors
from .domain import RankedStock, ResearchError
from .membership import eligible
from .portfolio import target_weights

STRATEGY_ID = "sector_peer_catchup"
EPOCH = date(2017, 1, 2)
MOVE_SESSIONS = 21
VOLUME_SESSIONS = 63
REFRESH_WEEKS = 4
MAX_SECTOR_SLOTS = 5


@dataclass(frozen=True)
class Peer:
    symbol: str
    sector: str
    issuer: str
    move: float
    liquidity: float


class SectorPeerCatchup:
    def __init__(self, dataset):
        membership = dataset.metadata.get("membership")
        if membership and membership.get("additional_symbols"):
            # A supplementary price request does not make a stock an index member.
            dataset = replace(
                dataset,
                metadata={
                    **dataset.metadata,
                    "membership": {**membership, "additional_symbols": []},
                },
            )
        self.dataset = dataset
        self.symbols = sorted(dataset.bars)
        self.columns = {symbol: i for i, symbol in enumerate(self.symbols)}
        if "SPY" not in self.columns:
            raise ResearchError(
                "Sector Peer Catch-up requires SPY total-return prices."
            )
        priced = [rows for rows in dataset.bars.values() if rows]
        self.days = calendar.sessions(
            min(rows[0].session for rows in priced),
            max(rows[-1].session for rows in priced),
        )
        self.index = {day: i for i, day in enumerate(self.days)}
        records = (
            *dated_sectors.development_archive(),
            *(dataset.dated_sector_history or ()),
        )
        self.timeline = (
            dated_sectors.SectorTimeline(records)
            if dataset.kind != "synthetic"
            else None
        )
        shape = (len(self.days), len(self.symbols))
        self.dollars = np.full(shape, np.nan)
        gross = np.full(shape, np.nan)
        available = {day: calendar.available_time(day) for day in self.days}
        for symbol, bars in dataset.bars.items():
            col = self.columns[symbol]
            previous = None
            for bar in bars:
                i = self.index[bar.session]
                if (
                    bar.available_at is not None
                    and bar.available_at > available[bar.session]
                ):
                    previous = None
                    continue
                if bar.volume > 0:
                    self.dollars[i, col] = float(bar.close) * bar.volume
                if previous is not None and previous[0] + 1 == i:
                    cash = (
                        bar.research_dividend or bar.dividend
                    ) + bar.research_distribution
                    value = bar.split * (bar.close + cash) / previous[1]
                    if value > 0:
                        gross[i, col] = float(value)
                previous = (i, bar.close)
        logged = np.log(gross)
        self.active = logged - logged[:, [self.columns["SPY"]]]

    def labels(self, day):
        if self.timeline is not None:
            return self.timeline.at(calendar.available_time(day))
        return {
            symbol: (sector, symbol)
            for symbol, sector in self.dataset.sectors.items()
            if sector in dated_sectors.LABELS
        }

    def candidates(self, day):
        eligible_names = eligible(self.dataset, day)
        labels = self.labels(day)
        names = eligible_names & labels.keys() & self.columns.keys()
        eligible_with_labels = len(names)
        end = self.index[day] + 1
        if end < VOLUME_SESSIONS:
            return {}, (len(eligible_names), eligible_with_labels, eligible_with_labels)
        moves = self.active[end - MOVE_SESSIONS : end].sum(axis=0)
        liquidity = np.median(self.dollars[end - VOLUME_SESSIONS : end], axis=0)
        choices = []
        for symbol in names:
            sector, issuer = labels[symbol]
            col = self.columns[symbol]
            if np.isfinite(moves[col]) and np.isfinite(liquidity[col]):
                choices.append(
                    Peer(
                        symbol, sector, issuer, float(moves[col]), float(liquidity[col])
                    )
                )
        deduplicated = {}
        for peer in sorted(choices, key=lambda item: (-item.liquidity, item.symbol)):
            deduplicated.setdefault(peer.issuer, peer)
        return (
            {item.symbol: item for item in deduplicated.values()},
            (
                len(eligible_names),
                eligible_with_labels,
                eligible_with_labels - len(choices),
            ),
        )

    @staticmethod
    def rank_sector(group):
        moves = np.array([stock.move for stock in group])
        ranked = []
        for index, stock in enumerate(group):
            peer_move = (
                float(np.median(np.delete(moves, index))) if len(group) > 1 else None
            )
            score = 0.0
            if peer_move is not None and peer_move > 0 and peer_move > stock.move:
                score = peer_move * min(peer_move - stock.move, peer_move)
            ranked.append(
                RankedStock(
                    stock.symbol,
                    score,
                    stock.sector,
                    {
                        "issuer": stock.issuer,
                        "median_dollar_volume": stock.liquidity,
                        "stock_excess_log_return": stock.move,
                        "peer_excess_log_return": peer_move,
                    },
                )
            )
        return sorted(
            ranked,
            key=lambda row: (
                -row.score,
                -row.components["median_dollar_volume"],
                row.symbol,
            ),
        )

    def rebuild(self, candidates, policy):
        groups = defaultdict(list)
        for item in sorted(candidates.values(), key=lambda item: item.symbol):
            groups[item.sector].append(item)
        liquidity = {
            sector: sum(item.liquidity for item in group)
            for sector, group in groups.items()
        }
        # The registered 20-stock policy covers at least one name per available sector.
        # When a caller asks for fewer slots, reserve them in the most liquid sectors.
        active_sectors = sorted(groups, key=lambda s: (-liquidity[s], s))[
            : policy.positions
        ]
        slots = dict.fromkeys(active_sectors, 1)
        while sum(slots.values()) < policy.positions:
            eligible_sectors = [
                s for s in slots if slots[s] < min(MAX_SECTOR_SLOTS, len(groups[s]))
            ]
            if not eligible_sectors:
                break
            chosen = min(
                eligible_sectors, key=lambda s: (-liquidity[s] / (1 + slots[s]), s)
            )
            slots[chosen] += 1
        return [
            row
            for sector in sorted(slots)
            for row in self.rank_sector(groups[sector])[: slots[sector]]
        ]

    def decision(self, day, policy, previous_targets):
        candidates, (members, labeled, missing_prices) = self.candidates(day)
        old = [candidates[name] for name in previous_targets if name in candidates]
        refresh = ((day - EPOCH).days // 7) % REFRESH_WEEKS == 0
        keep = (
            bool(old)
            and not refresh
            and len(old) == len(previous_targets)
            and max(Counter(item.sector for item in old).values()) <= MAX_SECTOR_SLOTS
        )
        picks = (
            [RankedStock(p.symbol, 0, p.sector, {"issuer": p.issuer}) for p in old]
            if keep
            else self.rebuild(candidates, policy)
        )
        weights, notes = target_weights(picks, policy)
        audit = {
            "members": members,
            "dated_identity_and_sector": labeled,
            "tradable_issuers": len(candidates),
            "quote_and_lookback_ineligible": missing_prices,
            "retained_selection": keep,
            "positive_signal_picks_at_refresh": None
            if keep
            else sum(item.score > 0 for item in picks),
            "target_issuers": {
                p.symbol: p.components["issuer"] for p in picks if p.symbol in weights
            },
        }
        return picks, [], weights, notes, audit

    def weekly_review(self, latest, policy):
        dated_sectors.require_inputs(self.dataset, latest)
        dates = calendar.weekly_review_sessions(self.days, latest, VOLUME_SESSIONS)
        if not dates:
            raise ResearchError(
                "This snapshot has no completed decision with enough weekly history."
            )
        previous = {}
        for day in dates:
            result = self.decision(day, policy, previous)
            previous = result[2]
        return dates[-1], result
