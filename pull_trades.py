#!/usr/bin/env python3
"""Downloads N days of public options trades from Derive. Safe to stop and restart.

No account is needed. Each row is one side of one trade.

  * The window is split into 7-day chunks that download at the same time.
  * Every page is saved as it arrives, so a failure resumes where it stopped.
  * The end time is fixed on the first run, so pages line up after a restart.
  * Each chunk compares the number of rows it got with the number it expected.

Derive's API policy limits sharing and commercial use of its data, so keep what you download private.

Usage: python pull_trades.py [days=90] [workers=3]
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from vol import TRADES

API = "https://api.lyra.finance/public/get_trade_history"
HERE = TRADES.parent
OUT = TRADES
STATE = HERE / "pull_state.json"
CHUNK_MS = 7 * 86400 * 1000
PAGE = 1000


def post(params: dict, tries: int = 8) -> dict | None:
    for i in range(tries):
        proc = subprocess.run(
            [
                "curl",
                "-sL",
                "--max-time",
                "120",
                "-X",
                "POST",
                API,
                "-H",
                "Content-Type: application/json",
                "-d",
                json.dumps(params),
            ],
            capture_output=True,
            text=True,
        )
        try:
            d = json.loads(proc.stdout)
            if "result" in d:
                return d["result"]
            if "Page size" in json.dumps(d.get("error", {})):
                params = {**params, "page_size": 999}
        except json.JSONDecodeError:
            pass
        time.sleep(min(60, 5 * (i + 1)))
    return None


def pull_chunk(idx: int, lo: int, hi: int) -> dict:
    final = HERE / f"chunk_{idx:02d}.jsonl"
    part = HERE / f"chunk_{idx:02d}.partial.jsonl"
    meta_p = HERE / f"chunk_{idx:02d}.meta.json"
    meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
    if final.exists() and meta.get("complete"):
        return {"idx": idx, "ok": True, "expected": meta["expected"], "fetched": meta["fetched"], "skipped": True}
    base = {"instrument_type": "option", "from_timestamp": lo, "to_timestamp": hi, "page_size": PAGE}
    if "expected" not in meta:
        first = post({**base, "page": 1})
        if first is None:
            return {"idx": idx, "ok": False, "err": "page 1 failed"}
        meta = {
            "expected": first["pagination"]["count"],
            "pages": first["pagination"]["num_pages"],
            "last_page": 0,
            "fetched": 0,
        }
        part.write_text("")
        with part.open("a") as fh:
            for r in first["trades"]:
                fh.write(json.dumps(r) + "\n")
        meta["last_page"] = 1
        meta["fetched"] = len(first["trades"])
        meta_p.write_text(json.dumps(meta))
    pg = meta["last_page"]
    with part.open("a") as fh:
        while pg < meta["pages"]:
            pg += 1
            res = post({**base, "page": pg})
            if res is None:
                meta_p.write_text(json.dumps(meta))
                return {"idx": idx, "ok": False, "err": f"page {pg}/{meta['pages']} failed", "partial": meta["fetched"]}
            for r in res["trades"]:
                fh.write(json.dumps(r) + "\n")
            fh.flush()
            meta["last_page"] = pg
            meta["fetched"] += len(res["trades"])
            meta_p.write_text(json.dumps(meta))
    part.replace(final)
    meta["complete"] = True
    meta_p.write_text(json.dumps(meta))
    flag = "" if meta["fetched"] == meta["expected"] else f"  <-- MISMATCH {meta['fetched'] - meta['expected']:+,}"
    print(
        f"chunk {idx:02d}: expected {meta['expected']:,} fetched {meta['fetched']:,} pages {meta['pages']}{flag}",
        flush=True,
    )
    return {"idx": idx, "ok": True, "expected": meta["expected"], "fetched": meta["fetched"]}


def unique_rows(lines):
    """Drop repeated rows.

    Both sides of a trade share one trade_id, so the key needs the account too.
    Using trade_id alone would silently drop half of the data.
    """
    seen = set()
    for line in lines:
        r = json.loads(line)
        key = (r["trade_id"], r["subaccount_id"])
        if key not in seen:
            seen.add(key)
            yield line


def main(days: int = 90, workers: int = 3) -> int:
    HERE.mkdir(parents=True, exist_ok=True)
    if STATE.exists():
        st = json.loads(STATE.read_text())
        chunks = [tuple(c) for c in st["chunks"]]
        print(
            f"resuming frozen window {st['from_ts']}..{st['to_ts']} ({st['days']}d), {len(chunks)} chunks, {workers} workers",
            flush=True,
        )
    else:
        to_ts = int(time.time() * 1000)
        from_ts = to_ts - days * 86400 * 1000
        chunks = []
        hi = to_ts
        while hi > from_ts:
            lo = max(from_ts, hi - CHUNK_MS)
            chunks.append((len(chunks), lo, hi))
            hi = lo
        STATE.write_text(json.dumps({"to_ts": to_ts, "from_ts": from_ts, "days": days, "chunks": chunks}))
        print(f"new window {from_ts}..{to_ts} ({days}d) in {len(chunks)} chunks, {workers} workers", flush=True)
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(lambda c: pull_chunk(*c), chunks))
    bad = [r for r in results if not r["ok"]]
    if bad:
        print("INCOMPLETE chunks (re-run to resume):", bad, file=sys.stderr, flush=True)
        return 1

    n = 0
    with OUT.open("w") as out:
        lines = (line for idx, _, _ in chunks for line in (HERE / f"chunk_{idx:02d}.jsonl").open())
        for line in unique_rows(lines):
            out.write(line)
            n += 1
    exp = sum(r["expected"] for r in results)
    fetched = sum(r["fetched"] for r in results)
    print(f"DONE in {time.time() - t0:.0f}s: expected {exp:,} fetched {fetched:,} unique {n:,} -> {OUT}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*map(int, sys.argv[1:3])))
