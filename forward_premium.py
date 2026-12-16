#!/usr/bin/env python3
"""Compares what options imply today with what prices have recently done.

realized vol  trailing 30 and 90 days, sampled hourly, 4-hourly and daily.
              The spread between the three is the measurement uncertainty.
implied vol   latest snapshot: the strike nearest 50 delta, plus 25 delta for skew
"""

from __future__ import annotations

import json
from collections import defaultdict

from vol import DAY_MS, HOUR_MS, SNAPSHOTS, TRADES, index_prices, realized_vol, resample


def main():
    rows = [json.loads(line) for line in TRADES.open()]
    tmax = max(r["timestamp"] for r in rows)
    raw = index_prices(rows)
    series, series4, seriesD = ({u: resample(v, ms) for u, v in raw.items()} for ms in (HOUR_MS, 4 * HOUR_MS, DAY_MS))

    snap = sorted(SNAPSHOTS.glob("surface_v2_*.json"))[-1]
    q = json.loads(snap.read_text())["quotes"]
    print(f"surface: {snap.name}   realized window ends: tape max ts\n")
    print(
        "Realized vol by sampling scheme (1h / 4h / daily). The spread across schemes IS the measurement uncertainty."
    )
    print(f"{'':<6}{'RV30 1h':>9}{'RV30 4h':>9}{'RV30 1d':>9}{'band':>14}{'RV90 1h':>10}{'RV90 4h':>9}{'RV90 1d':>9}")
    rvs = {}
    for u in ("BTC", "ETH", "HYPE"):
        r30 = [realized_vol(x[u], tmax - 30 * 86400e3, tmax, 24) for x in (series, series4, seriesD)]
        r90 = [realized_vol(x[u], tmax - 90 * 86400e3, tmax, 24) for x in (series, series4, seriesD)]
        rvs[u] = (r30, r90)
        print(
            f"{u:<6}{100 * r30[0]:>8.1f}%{100 * r30[1]:>8.1f}%{100 * r30[2]:>8.1f}%{100 * min(r30):>7.1f}-{100 * max(r30):.1f}%{100 * r90[0]:>9.1f}%{100 * r90[1]:>8.1f}%{100 * r90[2]:>8.1f}%"
        )
    print()
    for u in ("BTC", "ETH", "HYPE"):
        r30s, r90s = rvs[u]
        r30 = r30s[0]
        r90 = r90s[0]
        lo30, hi30 = min(r30s), max(r30s)
        byexp = defaultdict(list)
        for x in q:
            if x["underlying"] == u and x["iv"] and x["delta"] is not None:
                byexp[x["expiry_utc"]].append(x)
        print(f"## {u}  (RV30 {100 * r30:.1f}% hourly; band {100 * lo30:.1f}-{100 * hi30:.1f}%)")
        print(
            f"  {'expiry':<12}{'ATM IV':>8}{'25d put':>9}{'25d call':>9}{'skew':>7}{'VRP vs RV30':>13}{'VRP band':>16}{'2-sided':>9}"
        )
        for e in sorted(byexp):
            xs = byexp[e]
            atm = min(xs, key=lambda x: abs(abs(x["delta"]) - 0.5))
            p25 = min([x for x in xs if x["right"] == "P"] or xs, key=lambda x: abs(abs(x["delta"]) - 0.25))
            c25 = min([x for x in xs if x["right"] == "C"] or xs, key=lambda x: abs(abs(x["delta"]) - 0.25))
            two = sum(1 for x in xs if x["two_sided"])
            print(
                f"  {e:<12}{100 * atm['iv']:>7.1f}%{100 * p25['iv']:>8.1f}%{100 * c25['iv']:>8.1f}%{100 * (p25['iv'] - c25['iv']):>+6.1f}{100 * (atm['iv'] - r30):>+12.1f}vp{100 * (atm['iv'] - hi30):>+8.1f}..{100 * (atm['iv'] - lo30):+.1f}vp{two:>6}/{len(xs)}"
            )
        print()


if __name__ == "__main__":
    main()
