"""Volatility maths shared by the analysis scripts.

Prices are in USD per unit of the underlying and interest rates are zero.
Times are in milliseconds, as the exchange reports them.
"""

from __future__ import annotations

import bisect
import math
import os
from collections import defaultdict
from pathlib import Path

YEAR_MS = 365.25 * 86400 * 1000
HOUR_MS = 3_600_000
DAY_MS = 86_400_000

# Market data is not part of this repository. See the README for how to collect it.
DATA = Path(os.environ.get("DATA_DIR", Path(__file__).parent / "data"))
TRADES = DATA / "tape" / "options_90d.jsonl"
SNAPSHOTS = DATA / "snapshots"


def norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def black_scholes(spot: float, strike: float, years: float, sigma: float, call: bool) -> float:
    if years <= 0 or sigma <= 0:
        return max(spot - strike, 0) if call else max(strike - spot, 0)
    d1 = (math.log(spot / strike) + 0.5 * sigma * sigma * years) / (sigma * math.sqrt(years))
    d2 = d1 - sigma * math.sqrt(years)
    if call:
        return spot * norm_cdf(d1) - strike * norm_cdf(d2)
    return strike * norm_cdf(-d2) - spot * norm_cdf(-d1)


def implied_vol(price: float, spot: float, strike: float, years: float, call: bool) -> float | None:
    """Invert Black-Scholes by bisection. None when no volatility can give this price."""
    intrinsic = max(spot - strike, 0) if call else max(strike - spot, 0)
    if years <= 0 or price <= intrinsic + 1e-9 or price >= (spot if call else strike):
        return None
    lo, hi = 0.01, 5.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if black_scholes(spot, strike, years, mid, call) < price:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def resample(observations, bucket_ms: int = HOUR_MS) -> list[tuple[int, float]]:
    """Keep the last price in each time bucket.

    Sorting matters: the exchange returns trades newest first, so without it
    the dict would keep the first price in each bucket instead of the last.
    """
    last = {}
    for t, price in sorted(observations):
        last[t // bucket_ms] = (t, price)
    return sorted(last.values())


def realized_vol(series, start: float, end: float, min_obs: int = 6) -> float | None:
    """Annualised volatility of a (time, price) series between two times.

    Divides by the time that really passed, so gaps in the data don't bias it.
    """
    times = [t for t, _ in series]
    part = series[bisect.bisect_left(times, start) : bisect.bisect_right(times, end)]
    if len(part) < min_obs:
        return None
    total = sum(math.log(b[1] / a[1]) ** 2 for a, b in zip(part, part[1:]))
    years = sum((b[0] - a[0]) / YEAR_MS for a, b in zip(part, part[1:]))
    return math.sqrt(total / years) if years > 0 else None


def index_prices(rows) -> dict[str, list[tuple[int, float]]]:
    """Index price observations per underlying, taken from the trades themselves."""
    out = defaultdict(list)
    for r in rows:
        out[r["instrument_name"].split("-")[0]].append((r["timestamp"], float(r["index_price"])))
    return out
