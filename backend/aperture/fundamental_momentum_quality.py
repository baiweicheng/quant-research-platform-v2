"""Fundamental Momentum & Cash Quality v1.0.0."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal
import json
import math
import re

import numpy as np

from . import calendar, dated_sectors, filed_shares, membership, research_data
from .dated_sectors import SectorTimeline
from .domain import RankedStock, ResearchError
from .sectors import normalize

STRATEGY_ID = "fundamental_momentum_quality"
NAME = "Fundamental Momentum & Cash Quality"
LOOKBACK_DAYS = 252
SHRINK = 0.25
LAM_ALPHA = 0.0012
GAMMA_TURN = 0.0010
MIN_POS_WEIGHT = 0.0025
WEIGHT_UNIT = Decimal("0.000000001")

OCF_TAGS = (
    "NetCashProvidedByUsedInOperatingActivities",
    "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
)
NI_TAGS = (
    "NetIncomeLoss",
    "ProfitLoss",
    "NetIncomeLossAvailableToCommonStockholdersBasic",
)
TARGET_TAGS = ("Assets", *OCF_TAGS, *NI_TAGS)
ALLOWED_FORMS = ("10-K", "10-K/A", "10-Q", "10-Q/A")
ACC_RE = re.compile(r"\d{10}-\d{2}-\d{6}")
CU_RE = re.compile(r"/companyfacts/CIK(\d{10})\.json\?\{\}$")
CASHFLOW_ERROR = (
    "In Data, refresh SEC financial data and select the resulting Research snapshot."
)


def require_coverage(kind: str, metadata: dict, end: date) -> None:
    """Validate snapshot metadata required up to ``end`` without reading future records."""
    dated_sectors.require_coverage(kind, metadata, end)
    if kind == "synthetic":
        return
    if not metadata.get("fundamentals", {}).get("observation_ids"):
        raise ResearchError(CASHFLOW_ERROR)


def require_inputs(dataset, end: date) -> None:
    """Validate loaded dataset inputs required to run through ``end``."""
    dated_sectors.require_inputs(dataset, end)
    if dataset.kind == "synthetic":
        return
    if not dataset.sec_cashflow_facts:
        require_coverage(dataset.kind, dataset.metadata, end)
        raise ResearchError(CASHFLOW_ERROR)


def load_cashflow_facts(store, dataset, end: date) -> dict[str, dict[str, list[tuple]]]:
    """Load pinned SEC USD cash-flow, earnings, and asset facts filtered strictly <= ``end``."""
    require_coverage(dataset.kind, dataset.metadata, end)
    pinned = set(dataset.metadata.get("fundamentals", {}).get("observation_ids", ()))
    if not pinned:
        if dataset.kind == "synthetic":
            return dataset.sec_cashflow_facts or {}
        raise ResearchError(CASHFLOW_ERROR)

    max_end = str(end)
    result: dict[str, dict[str, list[tuple]]] = {}
    source_digests: dict[str, str] = {}

    with store.connect() as db:
        rows = db.execute(
            "SELECT id, resource, digest FROM observations WHERE provider='sec' "
            "AND resource LIKE '%/companyfacts/CIK%.json?{}'"
        )
        for item in rows:
            if item["id"] not in pinned:
                continue
            match = CU_RE.search(item["resource"])
            if not match:
                continue
            cik_pad = match[1]
            if cik_pad in source_digests and source_digests[cik_pad] != item["digest"]:
                raise ResearchError(
                    "This snapshot has conflicting SEC observations for an issuer. Refresh SEC financial data."
                )
            raw = filed_shares.observation_bytes(store, db, item)
            facts_json = json.loads(raw)
            if str(facts_json.get("cik", "")).zfill(10) != cik_pad:
                raise ResearchError(
                    "An original SEC companyfacts capture has an inconsistent issuer."
                )
            us_gaap = facts_json.get("facts", {}).get("us-gaap", {})
            cik_facts: dict[str, list[tuple]] = defaultdict(list)
            for tag in TARGET_TAGS:
                entries = us_gaap.get(tag, {}).get("units", {}).get("USD", ())
                for entry in entries:
                    filed = entry.get("filed", "")
                    fact_end = entry.get("end", "")
                    start = entry.get("start") or ""
                    form = entry.get("form", "")
                    accn = entry.get("accn", "")
                    val = entry.get("val")
                    if not (
                        "1990-01-01" <= filed <= max_end
                        and "1990-01-01" <= fact_end <= max_end
                        and fact_end <= filed
                        and (not start or ("1990-01-01" <= start <= fact_end))
                        and form in ALLOWED_FORMS
                        and ACC_RE.fullmatch(accn)
                        and isinstance(val, (int, float))
                        and not isinstance(val, bool)
                        and math.isfinite(val)
                    ):
                        continue
                    cik_facts[tag].append(
                        (filed, start, fact_end, form, accn, float(val))
                    )
            if cik_facts:
                result[cik_pad] = dict(cik_facts)
            source_digests[cik_pad] = item["digest"]

    if dataset.kind != "synthetic" and not result:
        raise ResearchError(CASHFLOW_ERROR)
    return result


def pit_quarterly_ttm(
    facts_for_cik: dict[str, list[tuple]], tags: tuple[str, ...], asof_str: str
) -> tuple[float | None, float | None, str | None]:
    """Reconstruct latest and prior-year TTM flow values strictly as of ``asof_str``."""
    cutoff = (date.fromisoformat(asof_str) - timedelta(days=1250)).isoformat()
    for tag in tags:
        entries = facts_for_cik.get(tag, ())
        if not entries:
            continue
        by_span = {}
        for filed, start, end, _form, accn, val in entries:
            if filed > asof_str or end < cutoff or end > filed or not start:
                continue
            dur = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
            if not (
                75 <= dur <= 105
                or 160 <= dur <= 205
                or 245 <= dur <= 300
                or 330 <= dur <= 400
            ):
                continue
            prev = by_span.get((start, end))
            if prev is None or (filed, accn) < (prev[0], prev[1]):
                by_span[(start, end)] = (filed, accn, val, dur)

        q_direct = {}
        ytd_by_start = defaultdict(list)
        annual_by_start = {}
        for (start, end), (filed, _accn, val, dur) in by_span.items():
            if 75 <= dur <= 105:
                if end not in q_direct or filed > q_direct[end][0]:
                    q_direct[end] = (filed, start, val)
            elif 330 <= dur <= 400:
                annual_by_start[start] = (end, filed, val)
            else:
                ytd_by_start[start].append((end, dur, filed, val))

        for start, items in ytd_by_start.items():
            items.sort()
            q1 = next(((e, v) for e, (_, s, v) in q_direct.items() if s == start), None)
            if q1 is None:
                continue
            q1_end, q1_val = q1
            q2_item = next(
                ((e, v) for e, d, _, v in items if 160 <= d <= 205 and e > q1_end), None
            )
            if q2_item and q2_item[0] not in q_direct:
                if (
                    75
                    <= (
                        date.fromisoformat(q2_item[0]) - date.fromisoformat(q1_end)
                    ).days
                    <= 105
                ):
                    q2_start = (
                        date.fromisoformat(q1_end) + timedelta(days=1)
                    ).isoformat()
                    q_direct[q2_item[0]] = (asof_str, q2_start, q2_item[1] - q1_val)
            if q2_item:
                q3_item = next(
                    (
                        (e, v)
                        for e, d, _, v in items
                        if 245 <= d <= 300 and e > q2_item[0]
                    ),
                    None,
                )
                if q3_item and q3_item[0] not in q_direct:
                    if (
                        75
                        <= (
                            date.fromisoformat(q3_item[0])
                            - date.fromisoformat(q2_item[0])
                        ).days
                        <= 105
                    ):
                        q3_start = (
                            date.fromisoformat(q2_item[0]) + timedelta(days=1)
                        ).isoformat()
                        q_direct[q3_item[0]] = (
                            asof_str,
                            q3_start,
                            q3_item[1] - q2_item[1],
                        )

        for start, (ann_end, _, ann_val) in annual_by_start.items():
            if ann_end in q_direct:
                continue
            ytd3 = [
                x
                for x in ytd_by_start.get(start, ())
                if 245 <= x[1] <= 300 and x[0] < ann_end
            ]
            if ytd3:
                ytd3.sort()
                e3, _, _, v3 = ytd3[-1]
                if (
                    75
                    <= (date.fromisoformat(ann_end) - date.fromisoformat(e3)).days
                    <= 105
                ):
                    q4_start = (date.fromisoformat(e3) + timedelta(days=1)).isoformat()
                    q_direct[ann_end] = (asof_str, q4_start, ann_val - v3)
                    continue
            qs_in_yr = sorted(
                (e, s, v)
                for e, (_, s, v) in q_direct.items()
                if start <= s < e < ann_end
            )
            if len(qs_in_yr) == 3:
                e3 = qs_in_yr[-1][0]
                if (
                    75
                    <= (date.fromisoformat(ann_end) - date.fromisoformat(e3)).days
                    <= 105
                ):
                    q4_start = (date.fromisoformat(e3) + timedelta(days=1)).isoformat()
                    q_direct[ann_end] = (
                        asof_str,
                        q4_start,
                        ann_val - sum(x[2] for x in qs_in_yr),
                    )

        q_list = sorted((e, s, v) for e, (_, s, v) in q_direct.items())
        if len(q_list) >= 4:
            last4 = q_list[-4:]
            span_days = (
                date.fromisoformat(last4[-1][0]) - date.fromisoformat(last4[0][1])
            ).days + 1
            if (
                340 <= span_days <= 390
                and (
                    date.fromisoformat(asof_str) - date.fromisoformat(last4[-1][0])
                ).days
                <= 550
            ):
                latest_ttm = sum(x[2] for x in last4)
                prior_ttm = None
                if len(q_list) >= 8:
                    prev4 = q_list[-8:-4]
                    pspan = (
                        date.fromisoformat(prev4[-1][0])
                        - date.fromisoformat(prev4[0][1])
                    ).days + 1
                    gap = (
                        date.fromisoformat(last4[0][0])
                        - date.fromisoformat(prev4[-1][0])
                    ).days
                    if 340 <= pspan <= 390 and 70 <= gap <= 120:
                        prior_ttm = sum(x[2] for x in prev4)
                return latest_ttm, prior_ttm, last4[-1][0]

        anns = sorted(
            (end, start, val)
            for start, (end, _, val) in annual_by_start.items()
            if (date.fromisoformat(asof_str) - date.fromisoformat(end)).days <= 550
        )
        if anns:
            latest_end, _, latest_val = anns[-1]
            prior_val = None
            for pend, _, pval in reversed(anns[:-1]):
                if (
                    340
                    <= (date.fromisoformat(latest_end) - date.fromisoformat(pend)).days
                    <= 390
                ):
                    prior_val = pval
                    break
            return latest_val, prior_val, latest_end
    return None, None, None


def pit_instant_pair(
    facts_for_cik: dict[str, list[tuple]], tags: tuple[str, ...], asof_str: str
) -> tuple[float | None, float | None, str | None]:
    """Read latest and year-earlier balance-sheet instant strictly as of ``asof_str``."""
    cutoff = (date.fromisoformat(asof_str) - timedelta(days=550)).isoformat()
    for tag in tags:
        pts = [
            (end, filed, accn, val)
            for filed, start, end, _form, accn, val in facts_for_cik.get(tag, ())
            if filed <= asof_str and end <= filed and not start
        ]
        if not pts:
            continue
        pts.sort()
        recent = [p for p in pts if p[0] >= cutoff]
        if not recent:
            continue
        latest_end, _, _, latest_val = recent[-1]
        ref_d = date.fromisoformat(latest_end)
        prior_val = None
        for pend, _, _, pval in reversed(pts):
            if 340 <= (ref_d - date.fromisoformat(pend)).days <= 390:
                prior_val = pval
                break
        if latest_val is not None:
            return latest_val, prior_val, latest_end
    return None, None, None


def sector_zscore(
    values_by_idx: dict[int, float], sectors_list: list[str]
) -> dict[int, float]:
    """Winsorize at [1%, 99%] cross-sectionally and z-score within GICS sector (min 5 peers)."""
    by_sec = defaultdict(list)
    all_vals = [
        (i, v) for i, v in values_by_idx.items() if v is not None and math.isfinite(v)
    ]
    if not all_vals:
        return {}
    vals_arr = np.array([v for _, v in all_vals])
    lo, hi = np.percentile(vals_arr, [1.0, 99.0])
    clipped = {i: max(lo, min(hi, v)) for i, v in all_vals}
    for i in clipped:
        by_sec[sectors_list[i]].append(i)
    g_mean = float(np.mean(list(clipped.values())))
    g_std = max(float(np.std(list(clipped.values()))), 1e-8)
    z = {}
    for idxs in by_sec.values():
        if len(idxs) >= 5:
            vs = [clipped[i] for i in idxs]
            m, sd = float(np.mean(vs)), max(float(np.std(vs)), 1e-8)
            for i in idxs:
                z[i] = max(-3.0, min(3.0, (clipped[i] - m) / sd))
        else:
            for i in idxs:
                z[i] = max(-3.0, min(3.0, (clipped[i] - g_mean) / g_std))
    return z


def solve_enhanced_index(
    R: np.ndarray,
    r_spy: np.ndarray,
    alpha: np.ndarray,
    sectors: list[str],
    w_prev: np.ndarray,
    *,
    lam_alpha: float = LAM_ALPHA,
    gamma_turn: float = GAMMA_TURN,
    shrink: float = SHRINK,
    max_pos: int = 20,
    w_max: float = 0.06,
    sec_max: float = 0.25,
    target_sum: float = 0.97,
    min_pos_weight: float = MIN_POS_WEIGHT,
) -> np.ndarray:
    """Solve cardinality-constrained enhanced index weights under shrunk single-index risk."""
    T, M = R.shape
    Rc = R - R.mean(axis=0, keepdims=True)
    rb = r_spy - r_spy.mean()
    S = (Rc.T @ Rc) / (T - 1) * 252.0
    c = (Rc.T @ rb) / (T - 1) * 252.0
    var_b = float((rb @ rb) / (T - 1) * 252.0)
    beta = c / max(var_b, 1e-12)
    resid = Rc - np.outer(rb, beta)
    psi = np.maximum((resid**2).sum(axis=0) / (T - 1) * 252.0, 1e-6)
    Sigma_sim = var_b * np.outer(beta, beta) + np.diag(psi)
    Sigma = (1.0 - shrink) * S + shrink * Sigma_sim

    sec_map = defaultdict(list)
    for i, s in enumerate(sectors):
        sec_map[s].append(i)
    sec_groups = [np.array(idx, dtype=int) for idx in sec_map.values()]
    eps = 1e-4

    def project(w: np.ndarray, groups: list[np.ndarray]) -> np.ndarray:
        w = np.clip(w, 0.0, w_max)
        for _ in range(10):
            for g in groups:
                ss = w[g].sum()
                if ss > sec_max:
                    w[g] *= sec_max / ss
            tot = w.sum()
            if tot > target_sum:
                w *= target_sum / tot
            elif tot < target_sum - 1e-9:
                rem = target_sum - tot
                for _ in range(4):
                    room = np.maximum(0.0, w_max - w)
                    for g in groups:
                        sr = max(0.0, sec_max - w[g].sum())
                        gr = room[g].sum()
                        if gr > sr:
                            room[g] *= sr / gr
                    rs = room.sum()
                    if rs <= 1e-12:
                        break
                    w += min(1.0, rem / rs) * room
                    rem = target_sum - w.sum()
                    if rem <= 1e-9:
                        break
        return np.clip(w, 0.0, w_max)

    L = float(np.linalg.norm(Sigma, ord=2)) + gamma_turn / eps
    step = 1.0 / max(L, 1e-6)
    w = project(
        w_prev.copy() if w_prev.sum() > 0 else np.full(M, target_sum / M), sec_groups
    )
    y = w.copy()
    t = 1.0
    for _ in range(70):
        diff = y - w_prev
        gt = gamma_turn * diff / np.sqrt(diff * diff + eps * eps)
        gr = lam_alpha * alpha - (Sigma @ y - c) - gt
        wn = project(y + step * gr, sec_groups)
        tn = 0.5 * (1.0 + math.sqrt(1.0 + 4.0 * t * t))
        y = wn + ((t - 1.0) / tn) * (wn - w)
        w = wn
        t = tn

    incumbents = [i for i in range(M) if w_prev[i] > 1e-6]
    top_relaxed = list(np.argsort(-w)[:35])
    active = sorted(set(incumbents) | set(top_relaxed))
    if len(active) > 35:
        active = sorted(
            set(incumbents)
            | set(list(np.argsort(-w)[: max(20, 35 - len(incumbents))])),
            key=lambda i: -w[i],
        )[:35]

    def solve_sub(
        idx_list: list[int], iters: int = 50, w_init: np.ndarray | None = None
    ) -> np.ndarray:
        idx = np.array(idx_list, dtype=int)
        Sig_sub = Sigma[np.ix_(idx, idx)]
        c_sub = c[idx]
        a_sub = alpha[idx]
        wp_sub = w_prev[idx]
        smap = defaultdict(list)
        for k, gi in enumerate(idx_list):
            smap[sectors[gi]].append(k)
        sgrps = [np.array(v, dtype=int) for v in smap.values()]
        L_sub = float(np.linalg.norm(Sig_sub, ord=2)) + gamma_turn / eps
        st = 1.0 / max(L_sub, 1e-6)
        ws = project(w[idx].copy() if w_init is None else w_init.copy(), sgrps)
        ys = ws.copy()
        ts = 1.0
        for _ in range(iters):
            df = ys - wp_sub
            gt = gamma_turn * df / np.sqrt(df * df + eps * eps)
            gr = lam_alpha * a_sub - (Sig_sub @ ys - c_sub) - gt
            wn = project(ys + st * gr, sgrps)
            tn = 0.5 * (1.0 + math.sqrt(1.0 + 4.0 * ts * ts))
            ys = wn + ((ts - 1.0) / tn) * (wn - ws)
            ws = wn
            ts = tn
        return ws

    cur = list(active)
    ws = solve_sub(cur, iters=50)
    while len(cur) > max_pos:
        drop_k = int(np.argmin(ws))
        cur.pop(drop_k)
        ws = np.delete(ws, drop_k)
        if len(cur) > max_pos and (len(cur) % 3 == 0 or len(cur) <= max_pos + 3):
            ws = solve_sub(cur, iters=30, w_init=ws)

    ws = solve_sub(cur, iters=80, w_init=ws)
    keep = [k for k in range(len(cur)) if ws[k] >= min_pos_weight]
    if keep and len(keep) < len(cur):
        cur = [cur[k] for k in keep]
        ws = solve_sub(cur, iters=80, w_init=ws[keep])
    else:
        ws = solve_sub(cur, iters=80, w_init=ws)

    full = np.zeros(M)
    full[np.array(cur, dtype=int)] = ws
    return full


def _synthetic_practice_facts(dataset) -> tuple[dict[str, tuple[str, str]], dict]:
    """Generate deterministic fictional SEC-shaped facts strictly for synthetic practice fixtures."""
    first = min(rows[0].session for rows in dataset.bars.values() if rows)
    last = max(rows[-1].session for rows in dataset.bars.values() if rows)
    quarter_ends: list[tuple[date, date]] = []
    yr = first.year - 2
    while yr <= last.year:
        for q_start_m, q_end_m, q_end_d in (
            (1, 3, 31),
            (4, 6, 30),
            (7, 9, 30),
            (10, 12, 31),
        ):
            qs = date(yr, q_start_m, 1)
            qe = date(yr, q_end_m, q_end_d)
            if qe <= last:
                quarter_ends.append((qs, qe))
        yr += 1

    synth_labels: dict[str, tuple[str, str]] = {}
    synth_sec: dict[str, dict[str, list[tuple]]] = {}
    for idx, sym in enumerate(sorted(s for s in dataset.bars if s != "SPY")):
        cik_pad = f"{900000 + idx:010d}"
        sec_name = normalize(dataset.sectors.get(sym, "Industrials"))
        if sec_name == "Unknown":
            sec_name = "Industrials"
        synth_labels[sym] = (sec_name, cik_pad)
        facts: dict[str, list[tuple]] = defaultdict(list)
        acc_seq = 1
        for qi, (qs, qe) in enumerate(quarter_ends):
            filed = (qe + timedelta(days=35)).isoformat()
            accn = f"{cik_pad}-{(qe.year % 100):02d}-{acc_seq:06d}"
            acc_seq += 1
            base_assets = 1e10 * (1.0 + 0.04 * (idx % 7))
            trend = 1.0 + 0.015 * math.sin(0.5 * qi + idx) + 0.008 * (idx % 5)
            ocf_q = base_assets * (0.025 + 0.004 * (idx % 4)) * trend
            ni_q = base_assets * (0.018 + 0.003 * ((idx + 1) % 4)) * trend
            facts["Assets"].append(
                (filed, "", qe.isoformat(), "10-Q", accn, base_assets)
            )
            facts[OCF_TAGS[0]].append(
                (filed, qs.isoformat(), qe.isoformat(), "10-Q", accn, ocf_q)
            )
            facts[NI_TAGS[0]].append(
                (filed, qs.isoformat(), qe.isoformat(), "10-Q", accn, ni_q)
            )
        synth_sec[cik_pad] = dict(facts)
    return synth_labels, synth_sec


def _build_timeline(dataset) -> SectorTimeline | None:
    if dataset.kind == "synthetic":
        if dataset.dated_sector_history:
            ordered = sorted(
                dataset.dated_sector_history, key=lambda row: row["timestamp"]
            )
            return SectorTimeline(ordered)
        return None
    by_ts = {
        row["timestamp"]: row
        for row in (
            *dated_sectors.development_archive(),
            *(dataset.dated_sector_history or ()),
        )
    }
    return SectorTimeline([by_ts[k] for k in sorted(by_ts)])


class FundamentalMomentumQuality:
    """Weekly enhanced-index model tilted toward cash quality and fundamental momentum."""

    def __init__(self, dataset):
        self.dataset = dataset
        self.timeline = _build_timeline(dataset)
        self.synth_labels: dict[str, tuple[str, str]] = {}
        if dataset.kind == "synthetic" and not dataset.sec_cashflow_facts:
            self.synth_labels, self.sec = _synthetic_practice_facts(dataset)
        else:
            self.sec = dataset.sec_cashflow_facts or {}
            if dataset.kind == "synthetic" and self.timeline is None:
                for idx, sym in enumerate(
                    sorted(s for s in dataset.bars if s != "SPY")
                ):
                    self.synth_labels[sym] = (
                        dataset.sectors.get(sym, "Industrials"),
                        f"{900000 + idx:010d}",
                    )
        self.rows = {
            sym: {b.session: b for b in bars} for sym, bars in dataset.bars.items()
        }
        self.issue_index = research_data.indexed_issues(dataset)
        self.all_days = sorted(
            {b.session for bars in dataset.bars.values() for b in bars}
        )
        self.days = self.all_days
        self.day_to_idx = {d: i for i, d in enumerate(self.all_days)}

    @staticmethod
    def _total_returns(sym_rows, win_days: list[date]) -> np.ndarray:
        out = np.empty(len(win_days) - 1)
        for k, (d0, d1) in enumerate(zip(win_days[:-1], win_days[1:])):
            b0, b1 = sym_rows[d0], sym_rows[d1]
            div = b1.research_dividend or b1.dividend
            out[k] = (
                float(
                    (b1.split * (b1.close + div + b1.research_distribution)) / b0.close
                )
                - 1.0
            )
        return out

    def decision(
        self, day: date, policy, previous_targets: dict[str, Decimal]
    ) -> tuple | None:
        """Compute weekly target portfolio and diagnostics strictly from <= ``day`` inputs."""
        if day not in self.day_to_idx or "SPY" not in self.rows:
            return None
        idx_d = self.day_to_idx[day]
        if idx_d < LOOKBACK_DAYS:
            return None
        win_days = self.all_days[idx_d - LOOKBACK_DAYS : idx_d + 1]
        win_21 = win_days[-21:]
        cutoff = calendar.available_time(day)

        members = membership.eligible(self.dataset, day) - {"SPY"}
        labels = (
            self.timeline.at(cutoff) if self.timeline is not None else self.synth_labels
        )
        blocked = research_data.blocked_inputs(
            self.dataset,
            members | {"SPY"},
            win_days[0],
            day,
            issue_index=self.issue_index,
        )
        if "SPY" in blocked or any(wd not in self.rows["SPY"] for wd in win_days):
            raise ResearchError(
                f"{NAME} requires complete SPY prices and actions for the selected period."
            )

        by_cik = {}
        for sym in sorted(members - blocked):
            lbl = labels.get(sym)
            if not lbl:
                continue
            sector = normalize(lbl[0])
            if lbl[0] in ("Telecommunication Services", "Telecommunications Services"):
                sector = "Communication Services"
            cik_pad = str(lbl[1]).zfill(10)
            cik_num = cik_pad.lstrip("0")
            if sector == "Unknown" or not cik_num:
                continue
            sym_rows = self.rows.get(sym, {})
            if not all(
                wd in sym_rows
                and (
                    sym_rows[wd].available_at is None
                    or sym_rows[wd].available_at <= cutoff
                )
                for wd in win_days
            ):
                continue
            adv_vals = [
                float(sym_rows[wd].close * sym_rows[wd].volume)
                for wd in win_21
                if sym_rows[wd].volume > 0
            ]
            if len(adv_vals) < 15:
                continue
            adv = float(np.median(adv_vals))
            if adv <= 0:
                continue
            cand = (sym in previous_targets, adv, sym, sector, cik_pad)
            if cik_pad not in by_cik or cand > by_cik[cik_pad]:
                by_cik[cik_pad] = cand

        cands = sorted(by_cik.values(), key=lambda item: item[2])
        m_count = len(cands)
        if m_count == 0:
            return (
                [],
                [],
                {},
                ["No eligible issuers met history, liquidity, and sector checks."],
                {"eligible": 0, "valid_alpha": 0, "ocf": 0},
            )

        r_spy = self._total_returns(self.rows["SPY"], win_days)
        returns_matrix = np.empty((LOOKBACK_DAYS, m_count))
        filing_cutoff = str(day - timedelta(days=1))

        f_ocf_a, f_accr_a, f_docf, f_droa = {}, {}, {}, {}
        for i, (_, _adv, sym, _sec, cik_pad) in enumerate(cands):
            returns_matrix[:, i] = self._total_returns(self.rows[sym], win_days)
            facts = self.sec.get(cik_pad)
            if not facts:
                continue
            assets, p_assets, _ = pit_instant_pair(facts, ("Assets",), filing_cutoff)
            if not assets or assets <= 0:
                continue
            ocf, p_ocf, _ = pit_quarterly_ttm(facts, OCF_TAGS, filing_cutoff)
            ni, p_ni, _ = pit_quarterly_ttm(facts, NI_TAGS, filing_cutoff)
            if ocf is not None:
                f_ocf_a[i] = ocf / assets
            if ocf is not None and ni is not None:
                f_accr_a[i] = (ocf - ni) / assets
            if ocf is not None and p_ocf is not None and p_assets and p_assets > 0:
                f_docf[i] = (ocf / assets) - (p_ocf / p_assets)
            if ni is not None and p_ni is not None and p_assets and p_assets > 0:
                f_droa[i] = (ni / assets) - (p_ni / p_assets)

        secs = [item[3] for item in cands]
        z_ocf = sector_zscore(f_ocf_a, secs)
        z_accr = sector_zscore(f_accr_a, secs)
        z_docf = sector_zscore(f_docf, secs)
        z_droa = sector_zscore(f_droa, secs)

        alpha_raw = np.zeros(m_count)
        valid_mask = np.zeros(m_count, dtype=bool)
        for i in range(m_count):
            comps = [m[i] for m in (z_ocf, z_accr, z_docf, z_droa) if i in m]
            if len(comps) >= 2:
                alpha_raw[i] = sum(comps) / len(comps)
                valid_mask[i] = True

        if valid_mask.sum() > 2:
            m_v = alpha_raw[valid_mask].mean()
            s_v = max(alpha_raw[valid_mask].std(), 1e-8)
            alpha_vec = np.where(valid_mask, (alpha_raw - m_v) / s_v, -2.5)
        else:
            alpha_vec = alpha_raw

        factor_audit = {
            "eligible": m_count,
            "valid_alpha": int(valid_mask.sum()),
            "ocf": len(f_ocf_a),
        }

        w_prev = np.array(
            [
                float(previous_targets.get(cands[i][2], Decimal("0")))
                for i in range(m_count)
            ]
        )
        w_opt = solve_enhanced_index(
            returns_matrix,
            r_spy,
            alpha_vec,
            secs,
            w_prev,
            lam_alpha=LAM_ALPHA,
            gamma_turn=GAMMA_TURN,
            shrink=SHRINK,
            max_pos=policy.positions,
            w_max=float(policy.max_weight),
            sec_max=float(policy.sector_cap),
            target_sum=float(Decimal("1") - policy.cash_reserve),
            min_pos_weight=MIN_POS_WEIGHT,
        )

        targets = {}
        sec_totals = defaultdict(Decimal)
        total_w = Decimal("0")
        cap_sum = Decimal("1") - policy.cash_reserve
        ranked = []
        chosen_idx = sorted(
            (i for i in range(m_count) if w_opt[i] > 1e-6),
            key=lambda i: (-w_opt[i], cands[i][2]),
        )[: policy.positions]
        for i in chosen_idx:
            sym, sec_name, cik_pad = cands[i][2], cands[i][3], cands[i][4]
            w_dec = Decimal(str(round(float(w_opt[i]), 9))).quantize(
                WEIGHT_UNIT, rounding=ROUND_DOWN
            )
            w_dec = min(
                w_dec,
                policy.max_weight,
                policy.sector_cap - sec_totals[sec_name],
                cap_sum - total_w,
            )
            if w_dec > Decimal("0"):
                targets[sym] = w_dec
                sec_totals[sec_name] += w_dec
                total_w += w_dec
                ranked.append(
                    RankedStock(
                        sym,
                        float(w_dec),
                        sec_name,
                        {
                            "issuer": cik_pad.lstrip("0"),
                            "alpha_z": float(alpha_vec[i]),
                            "median_dollar_volume": cands[i][1],
                        },
                    )
                )
        return ranked, [], targets, [], factor_audit

    def weekly_review(self, latest: date, policy):
        """Replay weekly decisions through the latest completed week for review mode."""
        decisions = calendar.weekly_review_sessions(
            self.days, latest, LOOKBACK_DAYS + 1
        )
        if not decisions:
            raise ResearchError(
                f"{NAME} needs at least {LOOKBACK_DAYS + 1} trading sessions before {latest}."
            )
        previous: dict[str, Decimal] = {}
        final_decision = None
        for day in decisions:
            outcome = self.decision(day, policy, previous)
            if outcome is not None:
                final_decision = outcome
                previous = outcome[2]
        if final_decision is None:
            raise ResearchError(
                f"{NAME} could not compute a weekly allocation on {decisions[-1]}."
            )
        return decisions[-1], final_decision
