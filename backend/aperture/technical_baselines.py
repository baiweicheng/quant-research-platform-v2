"""Classic close-based signals, with the same allocation policy as Research."""

from bisect import bisect_left, bisect_right
from datetime import date
from statistics import fmean

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from . import calendar
from .domain import TECHNICAL_BASELINE_WARMUPS, RankedStock, ResearchError
from .lifecycles import prepared
from .membership import eligible
from .portfolio import target_weights
from .research_data import indexed_issues
from .sectors import sectors_on


def _smoothed(values, period, alpha):
    average = fmean(values[:period])
    result = np.empty(len(values) - period + 1)
    result[0] = average
    for index, value in enumerate(values[period:], 1):
        average += alpha * (value - average)
        result[index] = average
    return result


def _sma(closes):
    fast = sliding_window_view(closes, 50).mean(axis=1)[150:]
    slow = sliding_window_view(closes, 200).mean(axis=1)
    return fast, slow


def _macd(closes):
    fast = _smoothed(closes, 12, 2 / 13)[14:]
    slow = _smoothed(closes, 26, 2 / 27)
    macd = fast - slow
    return macd[8:], _smoothed(macd, 9, 2 / 10)


def _rsi(closes):
    changes = np.diff(closes)
    gain = _smoothed(np.maximum(changes, 0), 14, 1 / 14)
    loss = _smoothed(np.maximum(-changes, 0), 14, 1 / 14)
    total = gain + loss
    rsi = np.divide(100 * gain, total, out=np.full_like(gain, 50), where=total > 0)
    return (rsi,)


def _long_signals(identifier, values):
    if identifier == "rsi_reversal":
        rsi = values[0]
        entries = np.r_[False, (rsi[:-1] <= 30) & (rsi[1:] > 30)]
        exits = np.r_[False, (rsi[:-1] >= 70) & (rsi[1:] < 70)]
    else:
        fast, slow = values
        distinct = ~np.isclose(fast, slow, rtol=1e-12, atol=0)
        entries = distinct & (fast > slow)
        exits = distinct & (fast < slow)
    # Equality leaves the previous stance intact. RSI begins flat until an
    # actual oversold recovery, while the first comparable averages set a regime.
    sequence = np.arange(1, len(entries) + 1)
    return np.maximum.accumulate(np.where(entries, sequence, 0)) > (
        np.maximum.accumulate(np.where(exits, sequence, 0))
    )


INDICATORS = {
    "sma_crossover": (_sma, ("sma_50", "sma_200")),
    "rsi_reversal": (_rsi, ("rsi_14",)),
    "macd_crossover": (_macd, ("macd", "signal_line")),
}


class TechnicalBaseline:
    def __init__(self, dataset, identifier, through):
        self.dataset = prepared(dataset)
        self.identifier = identifier
        self.warmup = TECHNICAL_BASELINE_WARMUPS[identifier]
        self.indicator, self.labels = INDICATORS[identifier]
        start = min(rows[0].session for rows in dataset.bars.values() if rows)
        self.days = calendar.sessions(start, through)
        self.index = {day: index for index, day in enumerate(self.days)}
        self.cutoffs = {day: calendar.available_time(day) for day in self.days}
        self.issues = indexed_issues(self.dataset)
        self.exclusions = set(self.dataset.metadata.get("research_exclusions", ()))
        self.histories = {}

    def _history(self, symbol):
        columns = np.full((len(self.days), len(self.labels)), np.nan)
        longs = np.zeros(len(self.days), dtype=bool)
        if self.issues is None and symbol in self.dataset.metadata.get(
            "unavailable_symbols", {}
        ):
            return columns, longs
        blocked = np.zeros(len(self.days), dtype=bool)
        for issue in (self.issues or {}).get(symbol, ()):
            if issue["kind"] != "cash_payment":
                start = bisect_left(self.days, date.fromisoformat(issue["start"]))
                end = bisect_right(self.days, date.fromisoformat(issue["end"]))
                blocked[start:end] = True
        positions, prices, splits = [], [], []
        for bar in self.dataset.bars.get(symbol, ()):
            index = self.index.get(bar.session)
            if index is None or blocked[index]:
                continue
            if (
                bar.available_at is not None
                and bar.available_at > self.cutoffs[bar.session]
            ):
                continue
            positions.append(index)
            prices.append(float(bar.close))
            splits.append(float(bar.split))
        # Restart across missing or unverified sessions instead of fabricating
        # a close or treating a multi-session move as a one-day change.
        boundaries = np.r_[
            0, np.flatnonzero(np.diff(positions) != 1) + 1, len(positions)
        ]
        for left, right in zip(boundaries, boundaries[1:]):
            if right - left < self.warmup:
                continue
            scales = np.cumprod(splits[left:right])
            closes = np.array(prices[left:right]) * scales
            if not (np.isfinite(closes).all() and (closes > 0).all()):
                raise ResearchError(
                    f"Check the closing prices and split ratios for {symbol}."
                )
            values = self.indicator(closes)
            first = positions[left] + self.warmup - 1
            stop = positions[right - 1] + 1
            longs[first:stop] = _long_signals(self.identifier, values)
            # Display price-derived indicators in units of the decision-day share.
            columns[first:stop] = np.transpose(values)
            if self.identifier != "rsi_reversal":
                columns[first:stop] /= scales[self.warmup - 1 :, None]
        return columns, longs

    def decision(self, day, policy):
        ranked, excluded = [], []
        index = self.index[day]
        sectors = sectors_on(self.dataset, day)
        for symbol in sorted(eligible(self.dataset, day) - self.exclusions):
            if symbol not in self.histories:
                self.histories[symbol] = self._history(symbol)
            values, longs = self.histories[symbol]
            if longs[index]:
                ranked.append(
                    RankedStock(
                        symbol,
                        1.0,
                        sectors.get(symbol, "Unknown"),
                        dict(zip(self.labels, map(float, values[index]))),
                    )
                )
            else:
                reason = (
                    f"Needs {self.warmup} consecutive verified closing prices available by their session cutoffs."
                    if np.isnan(values[index, 0])
                    else "No active long signal."
                )
                excluded.append({"symbol": symbol, "reason": reason})
        targets, notes = target_weights(ranked, policy)
        return ranked, excluded, targets, notes
