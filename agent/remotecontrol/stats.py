"""Latency and throughput statistics.

Report median, p95 and p99. The tail is what feels laggy, not the average.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List


def percentile(sorted_values: List[float], pct: float) -> float:
    if not sorted_values:
        return math.nan
    if len(sorted_values) == 1:
        return sorted_values[0]
    k = (len(sorted_values) - 1) * pct
    lo = int(math.floor(k))
    hi = int(math.ceil(k))
    if lo == hi:
        return sorted_values[lo]
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (k - lo)


@dataclass
class SampleSet:
    values: List[float] = field(default_factory=list)

    def add(self, v: float) -> None:
        self.values.append(v)

    def summary(self) -> dict:
        if not self.values:
            return {"n": 0}
        s = sorted(self.values)
        return {
            "n": len(s),
            "avg": sum(s) / len(s),
            "p50": percentile(s, 0.50),
            "p95": percentile(s, 0.95),
            "p99": percentile(s, 0.99),
            "min": s[0],
            "max": s[-1],
        }

    @staticmethod
    def fmt(summary: dict, unit: str = "ms", digits: int = 2) -> str:
        if not summary.get("n"):
            return "n=0"
        return (
            f"n={summary['n']} avg={summary['avg']:.{digits}f}{unit} "
            f"p50={summary['p50']:.{digits}f}{unit} p95={summary['p95']:.{digits}f}{unit} "
            f"p99={summary['p99']:.{digits}f}{unit} min={summary['min']:.{digits}f}{unit} "
            f"max={summary['max']:.{digits}f}{unit}"
        )


@dataclass
class SessionStats:
    """Collected on the client (phone) side for one session."""

    e2e_ms: SampleSet = field(default_factory=SampleSet)      # capture -> decoded on client
    net_ms: SampleSet = field(default_factory=SampleSet)       # capture -> received complete
    decode_ms: SampleSet = field(default_factory=SampleSet)    # decode call time
    host_encode_ms: SampleSet = field(default_factory=SampleSet)  # encode ns - capture ns
    input_rtt_ms: SampleSet = field(default_factory=SampleSet) # input send -> ack
    fps: float = 0.0
    frames_received: int = 0
    frames_dropped: int = 0
    fragments_lost: int = 0
    bytes_received: int = 0
    keyframes_received: int = 0
    queue_dropped: int = 0
