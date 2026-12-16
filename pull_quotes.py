#!/usr/bin/env python3
"""Saves the current quote, implied vol and greeks of every live option on Derive.

No account is needed. Uses the live v2 API (api.lyra.finance), because the
documented v3 API returned empty order books when this was written.

Usage:
    python pull_quotes.py                 # BTC and ETH
    python pull_quotes.py HYPE ZEC XAUT
    python pull_quotes.py --list          # every currency with live options
"""

from __future__ import annotations

import datetime as dt
import json
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from vol import SNAPSHOTS

API = "https://api.lyra.finance/public/"
OUT = SNAPSHOTS


def post(method: str, params: dict) -> dict | None:
    """v2 rejects bare urllib with 403; curl's default UA is accepted."""
    proc = subprocess.run(
        [
            "curl",
            "-sL",
            "--max-time",
            "60",
            "-X",
            "POST",
            API + method,
            "-H",
            "Content-Type: application/json",
            "-d",
            json.dumps(params),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def options_for(currency: str) -> list[dict]:
    r = post("get_instruments", {"currency": currency, "instrument_type": "option", "expired": False})
    return r["result"] if r and "result" in r else []


def total_oi(node) -> float:
    """v2 nests open interest per margin manager: {"PM":[...], "PM2":[...], "SM":[...]}."""
    if not isinstance(node, dict):
        return 0.0
    return sum(
        num(entry.get("current_open_interest")) or 0.0
        for entries in node.values()
        if isinstance(entries, list)
        for entry in entries
        if isinstance(entry, dict)
    )


def ticker(name: str) -> dict | None:
    r = post("get_ticker", {"instrument_name": name})
    if not r or "result" not in r:
        return None
    d = r["result"]
    op = d.get("option_pricing") or {}
    det = d.get("option_details") or {}
    if not op or not det:
        return None

    bid, ask = num(d.get("best_bid_price")), num(d.get("best_ask_price"))
    bid_iv, ask_iv = num(op.get("bid_iv")), num(op.get("ask_iv"))
    two_sided = bool(bid and ask and bid > 0 and ask > 0)

    expiry = det.get("expiry")
    return {
        "instrument": name,
        "underlying": d.get("base_currency"),
        "strike": num(det.get("strike")),
        "right": det.get("option_type"),
        "expiry_utc": dt.datetime.fromtimestamp(expiry, dt.UTC).date().isoformat() if expiry else None,
        "index": num(d.get("index_price")),
        "mark": num(d.get("mark_price")),
        "iv": num(op.get("iv")),
        "delta": num(op.get("delta")),
        "gamma": num(op.get("gamma")),
        "vega": num(op.get("vega")),
        "theta": num(op.get("theta")),
        "forward": num(op.get("forward_price")),
        # Live book -- genuine on v2, always zero on v3.
        "bid": bid,
        "ask": ask,
        "bid_size": num(d.get("best_bid_amount")),
        "ask_size": num(d.get("best_ask_amount")),
        "bid_depth_5pct": num(d.get("five_percent_bid_depth")),
        "ask_depth_5pct": num(d.get("five_percent_ask_depth")),
        "two_sided": two_sided,
        # Vol-space spread is the right unit for options: a price spread that
        # looks tight on a cheap wing can be enormous in vol terms.
        "spread_vol_pts": (ask_iv - bid_iv) * 100 if (two_sided and bid_iv and ask_iv and ask_iv > 0) else None,
        "spread_pct": 200 * (ask - bid) / (ask + bid) if two_sided else None,
        "open_interest": total_oi(d.get("open_interest")),
        # Per-instrument fee rates, straight from the venue -- do not hard-code
        # these: Derive's canonical fee schedule page is a 404.
        "maker_fee_rate": num(d.get("maker_fee_rate")),
        "taker_fee_rate": num(d.get("taker_fee_rate")),
        "base_fee": num(d.get("base_fee")),
        "fee_cap_pct_of_premium": num(d.get("mark_price_fee_rate_cap")),
    }


def report(rows: list[dict], underlyings: list[str]) -> None:
    print(f"\n{'cur':<7}{'quotes':>8}{'2-sided':>9}{'%':>6}{'med vol spr':>13}{'med spr %':>11}{'total OI':>14}")
    for u in underlyings:
        sub = [r for r in rows if r["underlying"] == u]
        if not sub:
            continue
        two = [r for r in sub if r["two_sided"]]
        vs = [r["spread_vol_pts"] for r in two if r["spread_vol_pts"] is not None]
        ps = [r["spread_pct"] for r in two if r["spread_pct"] is not None]
        print(
            f"{u:<7}{len(sub):>8}{len(two):>9}{100 * len(two) / len(sub):>5.0f}%"
            f"{(f'{statistics.median(vs):.1f}' if vs else '—'):>13}"
            f"{(f'{statistics.median(ps):.1f}%' if ps else '—'):>11}"
            f"{sum(r['open_interest'] for r in sub):>14,.0f}"
        )

    live = [r for r in rows if r["two_sided"]]
    if not live:
        print(
            "\nNo two-sided markets found. On the LIVE v2 host that is a real "
            "result, not an artefact — but sanity-check ETH-PERP before trusting it."
        )
        return

    print("\ntightest two-sided markets (vol points):")
    for r in sorted(live, key=lambda x: x["spread_vol_pts"] or 9e9)[:10]:
        print(
            f"  {r['instrument']:<26} {r['bid']:>9.2f} x{r['bid_size']:<7.1f}"
            f"{r['ask']:>10.2f} x{r['ask_size']:<7.1f}"
            f" {r['spread_vol_pts']:>5.1f}vp  IV {r['iv']:>6.1%}  OI {r['open_interest']:>10,.0f}"
        )


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if "--list" in sys.argv:
        r = post("get_all_currencies", {})
        found = []
        for c in (r or {}).get("result", []):
            cur = c.get("currency")
            if cur and options_for(cur):
                found.append(cur)
        print(f"currencies with live options ({len(found)}): {', '.join(sorted(found))}")
        return 0

    wanted = [a.upper() for a in args] or ["BTC", "ETH"]
    targets: list[str] = []
    for cur in wanted:
        names = [i["instrument_name"] for i in options_for(cur) if i.get("is_active")]
        print(f"{cur}: {len(names):,} live options")
        targets += names
    if not targets:
        print("no live options for those underlyings; try --list", file=sys.stderr)
        return 1

    with ThreadPoolExecutor(max_workers=12) as pool:
        rows = [r for r in pool.map(ticker, targets) if r]

    stamp = dt.datetime.now(dt.UTC)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"surface_v2_{stamp:%Y%m%dT%H%M%SZ}.json"
    path.write_text(
        json.dumps({"captured_utc": stamp.isoformat(), "source": API, "underlyings": wanted, "quotes": rows}, indent=2)
    )
    print(f"\ncaptured {len(rows):,}/{len(targets):,} -> {path.name}")
    report(rows, wanted)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
