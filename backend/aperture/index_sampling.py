"""Allocate index exposure to sectors within position and weight limits."""

import numpy as np


def allocate_proportionally(raw, caps, total):
    """Redistribute target cash to positive-weight stocks or sectors up to caps."""
    desired = min(total, float(np.sum(caps)))
    result = np.zeros(len(raw))
    active = np.ones(len(raw), dtype=bool)
    while desired > 1e-13 and active.any():
        indices = np.flatnonzero(active)
        proposal = desired * raw[indices] / raw[indices].sum()
        capacity = caps[indices]
        tight = proposal >= capacity
        if not tight.any():
            result[indices] = proposal
            break
        saturated = indices[tight]
        result[saturated] = capacity[tight]
        active[saturated] = False
        desired -= float(capacity[tight].sum())
    return result


def sector_slots(demand, available, total, cap):
    result = np.zeros(len(demand), dtype=int)
    if total >= len(demand):
        result[:] = 1
    total = min(total, int(available.sum()))
    while int(result.sum()) < total:
        before = np.maximum(0, demand - cap * result)
        after = np.maximum(0, before - cap)
        gain = before**2 - after**2
        gain[result >= available] = -np.inf
        result[int(np.argmax(gain))] += 1
    return result
