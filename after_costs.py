#!/usr/bin/env python3
"""Takes the cost of crossing the spread off the premium, then describes the market in the sample.

Uses only options near 50 delta with both a bid and an ask.
"""

from __future__ import annotations

import json
import statistics as st
from collections import defaultdict

from vol import SNAPSHOTS, TRADES, index_prices, realized_vol, resample


def main():
    snap = sorted(SNAPSHOTS.glob("surface_v2_*.json"))[-1]
    q = json.loads(snap.read_text())["quotes"]
    rows = [json.loads(line) for line in TRADES.open()]
    tmax = max(r["timestamp"] for r in rows)
    ser = {u: resample(v) for u, v in index_prices(rows).items()}
    print(f"surface: {snap.name}\n## Friction-adjusted VRP (near-ATM |delta| 0.35-0.65, two-sided only)")
    print(f"{'':<5}{'expiry':<12}{'ATM IV':>8}{'RV30':>7}{'VRP':>7}{'½-spread(vp)':>13}{'VRP-½spr':>10}{'n':>4}")
    for u in ("BTC", "ETH", "HYPE"):
        r30 = realized_vol(ser[u], tmax - 30 * 86400e3, tmax)
        byexp = defaultdict(list)
        for x in q:
            if (
                x["underlying"] == u
                and x["two_sided"]
                and x["spread_vol_pts"]
                and x["delta"]
                and 0.35 < abs(x["delta"]) < 0.65
            ):
                byexp[x["expiry_utc"]].append(x)
        for e in sorted(byexp):
            xs = byexp[e]
            iv = st.median(x["iv"] for x in xs)
            hs = st.median(x["spread_vol_pts"] for x in xs) / 2
            v = 100 * (iv - r30)
            print(f"{u:<5}{e:<12}{100 * iv:>7.1f}%{100 * r30:>6.1f}%{v:>+6.1f}{hs:>12.1f}{v - hs:>+10.1f}{len(xs):>4}")
    print("\n## Regime in sample")
    for u in ("BTC", "ETH", "HYPE", "ZEC"):
        s = ser[u]
        px = [p for _, p in s]
        ret = px[-1] / px[0] - 1
        peak = px[0]
        mdd = 0
        for p in px:
            peak = max(peak, p)
            mdd = min(mdd, p / peak - 1)
        daily = {}
        for t, p in s:
            daily[t // 86400000] = p
        d = [daily[k] for k in sorted(daily)]
        dr = [d[k] / d[k - 1] - 1 for k in range(1, len(d))]
        print(
            f"  {u:<5} 90d return {100 * ret:+6.1f}%   max drawdown {100 * mdd:6.1f}%   worst day {100 * min(dr):+6.1f}%   best day {100 * max(dr):+6.1f}%   days<-10%: {sum(1 for x in dr if x < -0.10)}   days<-5%: {sum(1 for x in dr if x < -0.05)}"
        )


if __name__ == "__main__":
    main()
