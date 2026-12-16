#!/usr/bin/env python3
"""Were option prices too high or too low? Tests every trade on an option that has since expired.

  implied vol at trade  Black-Scholes inversion of the exchange's mark price
  settlement            the exchange's own settlement price
  realized vol          from hourly index prices between the trade and expiry
  excess                (payoff at settlement - mark) * amount   positive: the option was cheap
  premium (VRP)         implied vol - realized vol               positive: the option was expensive

Only the taker side is used, so each trade counts once. Marks below 0.05% of spot
are skipped because their implied vol is unstable.
"""

from __future__ import annotations

import bisect
import datetime as dt
import json
import statistics as st
import subprocess
from collections import defaultdict

from vol import DATA, TRADES, YEAR_MS, implied_vol, index_prices, realized_vol, resample

SETTLEMENT_API = "https://api.lyra.finance/public/get_option_settlement_prices"
SETTLEMENTS = DATA / "settlements.json"


def load_settlements() -> dict[tuple[str, int], float]:
    """Settlement prices by (currency, expiry). Saved on first use, so later runs need no network."""
    if not SETTLEMENTS.exists():
        found = []
        for cur in ("BTC", "ETH", "HYPE", "SOL", "ZEC", "XRP", "XAUT", "ADA"):
            cmd = ["curl", "-sL", "--max-time", "60", "-X", "POST", SETTLEMENT_API]
            cmd += ["-H", "Content-Type: application/json", "-d", json.dumps({"currency": cur})]
            out = subprocess.run(cmd, capture_output=True, text=True).stdout
            try:
                result = json.loads(out)["result"]
            except (json.JSONDecodeError, KeyError):
                # Falling back to trade prices here would change the results without saying so.
                raise SystemExit(f"Could not load {cur} settlement prices. Try again later.") from None
            items = (
                result if isinstance(result, list) else next((v for v in result.values() if isinstance(v, list)), [])
            )
            for it in items:
                if it.get("utc_expiry_sec") is not None and it.get("price") not in (None, "", "0"):
                    found.append([cur, int(float(it["utc_expiry_sec"])) * 1000, float(it["price"])])
        SETTLEMENTS.write_text(json.dumps(found))
    return {(cur, expiry): price for cur, expiry, price in json.loads(SETTLEMENTS.read_text())}


def main():
    rows = [json.loads(line) for line in TRADES.open()]
    tmax = max(r["timestamp"] for r in rows)
    hourly = {u: resample(v) for u, v in index_prices(rows).items()}
    hts = {u: [t for t, _ in s] for u, s in hourly.items()}
    hpx = {u: [p for _, p in s] for u, s in hourly.items()}

    exch = load_settlements()
    print(f"exchange settlement prices loaded: {len(exch):,} (currency, expiry) pairs\n")
    settle_src = {"exchange": 0, "proxy": 0}

    def settle_proxy(u, exp_ts, window_ms=90 * 60000):
        ts = hts[u]
        k = bisect.bisect_left(ts, exp_ts)
        cands = [i for i in (k - 1, k) if 0 <= i < len(ts) and abs(ts[i] - exp_ts) <= window_ms]
        if not cands:
            return None
        i = min(cands, key=lambda i: abs(ts[i] - exp_ts))
        return hpx[u][i]

    def settle(u, exp_ts):
        v = exch.get((u, int(exp_ts)))
        if v is not None:
            settle_src["exchange"] += 1
            return v
        v = settle_proxy(u, exp_ts)
        if v is not None:
            settle_src["proxy"] += 1
        return v

    # --- validate the settlement method against the exchange's own settlement prices ---
    print("## Settlement-price validation: tape-print proxy vs exchange settlement, all in-window expiries")
    errs = []
    for (cur, e), sp in exch.items():
        if cur not in hts or not (tmax - 90 * 86400e3 <= e <= tmax):
            continue
        mine = settle_proxy(cur, e)
        if mine:
            errs.append((cur, e // 1000, sp, mine, 1e4 * abs(mine - sp) / sp))
    if errs:
        bps = [x[4] for x in errs]
        print(
            f"  {len(errs)} settled expiries compared | abs error: median {st.median(bps):.1f} bp, max {max(bps):.1f} bp"
        )
        for cur, e, true, mine, b in sorted(errs, key=lambda x: -x[4])[:3]:
            print(
                f"    worst: {cur} {dt.datetime.fromtimestamp(e, dt.UTC):%Y-%m-%d} exchange {true:,.2f} tape {mine:,.2f} ({b:.1f} bp)"
            )
    else:
        print("  (could not fetch exchange settlement prices)")
    print()

    # --- backtest ---
    fills = []
    skipped = defaultdict(int)
    for r in rows:
        if r["liquidity_role"] != "taker":
            continue
        p = r["instrument_name"].split("-")
        if len(p) != 4:
            continue
        u, right = p[0], p[3]
        K = float(p[2].replace("_", "."))
        exp_ts = dt.datetime.strptime(p[1], "%Y%m%d").replace(tzinfo=dt.UTC, hour=8).timestamp() * 1000
        if exp_ts > tmax:
            continue
        S0 = float(r["index_price"])
        mark = float(r["mark_price"])
        tp = float(r["trade_price"])
        amt = float(r["trade_amount"])
        if u not in hts:
            skipped["no series"] += 1
            continue
        ST = settle(u, exp_ts)
        if ST is None:
            skipped["no settlement print"] += 1
            continue
        T = (exp_ts - r["timestamp"]) / YEAR_MS
        if T <= 0:
            skipped["T<=0"] += 1
            continue
        if mark < 0.0005 * S0:
            skipped["mark<5bp spot"] += 1
            continue
        iv = implied_vol(mark, S0, K, T, right == "C")
        if iv is None:
            skipped["no IV"] += 1
            continue
        rv = realized_vol(hourly[u], r["timestamp"], exp_ts)
        payoff = max(ST - K, 0) if right == "C" else max(K - ST, 0)
        buyer_is_taker = r["direction"] == "buy"
        fills.append(
            dict(
                u=u,
                right=right,
                K=K,
                S0=S0,
                ST=ST,
                T_days=T * 365.25,
                mark=mark,
                tp=tp,
                amt=amt,
                iv=iv,
                rv=rv,
                payoff=payoff,
                excess_mark=(payoff - mark) * amt,
                taker_pnl=((payoff - tp) if buyer_is_taker else (tp - payoff)) * amt,
                notional=amt * S0,
                mny=K / S0 - 1,
                buyer_is_taker=buyer_is_taker,
            )
        )
    print(
        f"## Backtest universe: {len(fills):,} expired fills usable; settlement source {settle_src}; skipped {dict(skipped)}\n"
    )

    def tenor(d):
        return "0-2d" if d < 2 else "2-7d" if d < 7 else "7-30d" if d < 30 else "30d+"

    def mbk(m, right):
        # moneyness from the OPTION's point of view: OTM/ATM/ITM
        x = m if right == "C" else -m
        return "ITM>5%" if x < -0.05 else "near-ATM" if x < 0.05 else "OTM 5-15%" if x < 0.15 else "OTM>15%"

    def summarize(label, fs):
        if len(fs) < 30:
            return
        prem = sum(f["mark"] * f["amt"] for f in fs)
        ex = sum(f["excess_mark"] for f in fs)
        nt = sum(f["notional"] for f in fs)
        vrp = [f["iv"] - f["rv"] for f in fs if f["rv"]]
        buyer_won = sum(1 for f in fs if f["excess_mark"] > 0) / len(fs)
        tk = sum(f["taker_pnl"] for f in fs)
        # concentration: drop the top 1% of fills by |excess| -- if the headline moves a lot, it is a few blocks, not the marks
        k = max(1, len(fs) // 100)
        trimmed = sorted(fs, key=lambda f: -abs(f["excess_mark"]))[k:]
        ex_t = sum(f["excess_mark"] for f in trimmed)
        prem_t = sum(f["mark"] * f["amt"] for f in trimmed)
        print(
            f"  {label:<28} n={len(fs):>6,}  IV {100 * st.mean(f['iv'] for f in fs):5.1f}%  RV {100 * st.mean(f['rv'] for f in fs if f['rv']):5.1f}%  "
            f"VRP {100 * st.median(vrp) if vrp else float('nan'):+5.1f}vp  | payoff-mark: {100 * ex / prem:+6.1f}% of prem  ex-top-1%: {100 * ex_t / prem_t:+6.1f}%  ({1e4 * ex / nt:+5.1f} bp)  buyer won {100 * buyer_won:4.0f}%  | taker P&L ${tk:,.0f}"
        )

    print("## Were marks rich or cheap?  (excess = payoff − mark; VRP = IV_at_fill − RV_to_expiry, median)")
    print("### by underlying")
    for u in ("BTC", "ETH", "HYPE", "SOL", "ZEC", "XRP", "XAUT"):
        summarize(u, [f for f in fills if f["u"] == u])
    for u in ("BTC", "ETH", "HYPE"):
        fs = [f for f in fills if f["u"] == u]
        print(f"### {u} by tenor at fill")
        for t in ("0-2d", "2-7d", "7-30d", "30d+"):
            summarize(t, [f for f in fs if tenor(f["T_days"]) == t])
        print(f"### {u} by moneyness × right")
        for right in ("C", "P"):
            for m in ("ITM>5%", "near-ATM", "OTM 5-15%", "OTM>15%"):
                summarize(
                    f"{'call' if right == 'C' else 'put'} {m}",
                    [f for f in fs if f["right"] == right and mbk(f["mny"], right) == m],
                )
    print()
    print("## Systematic-strategy P&L over the 90 days (every expired fill, held to expiry)")
    for u in ("BTC", "ETH", "HYPE"):
        fs = [f for f in fills if f["u"] == u]
        prem = sum(f["mark"] * f["amt"] for f in fs)
        long_mark = sum(f["excess_mark"] for f in fs)
        long_real = sum((f["payoff"] - f["tp"]) * f["amt"] for f in fs if f["buyer_is_taker"])
        prem_l = sum(f["tp"] * f["amt"] for f in fs if f["buyer_is_taker"])
        short_real = sum((f["tp"] - f["payoff"]) * f["amt"] for f in fs if not f["buyer_is_taker"])
        prem_s = sum(f["tp"] * f["amt"] for f in fs if not f["buyer_is_taker"])
        print(
            f"  {u}: LONG every option at mark {100 * long_mark / prem:+.1f}% of premium | takers who BOUGHT (at ask) {100 * long_real / prem_l:+.1f}% | takers who SOLD (at bid) {100 * short_real / prem_s:+.1f}%"
        )


if __name__ == "__main__":
    main()
