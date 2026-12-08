#!/usr/bin/env python3
"""CJ's 40x example, measured on hourly Coinbase candles (2026-12-08, Claude).

CJ: "40x with a 10% swing can turn 10 into 50, and with pyramiding each 2.50 in profit can turn
the 10 into 12.5x40 and then 17.5x40 etc etc"

For every starting hour, open a long with $10 margin at leverage L at that hour's close.
  plain:     hold until price is +10% from entry (win) or the position is liquidated (loss).
  pyramided: same, but whenever equity has grown by $2.50 since the last top-up, re-size the
             position to L x equity at that hour's close (all profit goes back in as margin).
Liquidation: equity <= maint_margin x notional, checked against each hour's low BEFORE its high
(when both happen inside one hour we cannot see the order, so the loss is assumed: conservative).
Fees: fee_bps on every change in notional. Funding: funding_apr on the notional, hourly.
Horizon: 60 days; a trade still open then is closed at that hour's close.
Research only. No orders.
"""
import json
import math
import sqlite3
import statistics as st
import sys
import time

sys.path.insert(0, "/Users/chris/SchafferAI-data/claude_apex_pyramid")
import pyramid as P  # noqa: E402

DB = "/Users/chris/Downloads/APEX System/APEX_v09_Cross_AI_Handoff/data/market_2026-10-03.sqlite"


def load(pair, interval):
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    src = con.execute("SELECT source, COUNT(*) FROM candles WHERE pair=? AND interval=? GROUP BY source ORDER BY 2 DESC",
                      (pair, interval)).fetchall()
    source = src[0][0]
    rows = con.execute("SELECT ts, open, high, low, close FROM candles WHERE source=? AND pair=? AND interval=? ORDER BY ts",
                       (source, pair, interval)).fetchall()
    con.close()
    return source, rows


def run(rows, i0, lev, pyramid, mm, fee_bps, funding_apr, target=0.10, horizon_h=24 * 60, margin=10.0, step=2.50):
    fee = fee_bps / 1e4
    hourly_funding = funding_apr / (365 * 24)
    p0 = rows[i0][4]
    notional = lev * margin
    qty = notional / p0
    cash = margin - notional - fee * notional          # negative: borrowed
    last_topup_equity = cash + qty * p0
    adds = 0
    for j in range(i0 + 1, min(i0 + 1 + horizon_h, len(rows))):
        _, o, h, l, c = rows[j]
        if cash + qty * l <= mm * qty * l:
            return 0.0, "liquidated", j - i0, adds
        if h >= p0 * (1 + target):
            px = p0 * (1 + target)
            return max(cash + qty * px - fee * qty * px, 0.0), "target", j - i0, adds
        cash -= hourly_funding * qty * c
        eq = cash + qty * c
        if pyramid and eq - last_topup_equity >= step:
            new_qty = lev * eq / c
            cash -= (new_qty - qty) * c + fee * abs(new_qty - qty) * c
            qty = new_qty
            last_topup_equity = cash + qty * c
            adds += 1
    _, o, h, l, c = rows[min(i0 + horizon_h, len(rows) - 1)]
    return max(cash + qty * c - fee * qty * c, 0.0), "horizon", horizon_h, adds


def summarise(results, margin=10.0):
    mult = [r[0] / margin for r in results]
    wins = [r for r in results if r[1] == "target"]
    liq = [r for r in results if r[1] == "liquidated"]
    return {"starts": len(results), "p_target": len(wins) / len(results), "p_liquidated": len(liq) / len(results),
            "mean_multiple": sum(mult) / len(mult), "median_multiple": st.median(mult),
            "mean_multiple_when_target": (sum(r[0] for r in wins) / len(wins) / margin) if wins else 0.0,
            "median_hours_to_liquidation": st.median([r[2] for r in liq]) if liq else None,
            "mean_topups_when_target": (sum(r[3] for r in wins) / len(wins)) if wins else 0.0}


def main():
    out = {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "db": DB, "pairs": {}}
    for pair in ("BTC-USD", "ETH-USD"):
        src, rows = load(pair, 60)
        daily = P.load_sqlite(DB, pair)
        states, _ = P.classify_states(daily)
        day_state = {daily["ts"][i] // 86400: states[i] for i in range(len(states))}
        # Every 6th hour as a start keeps the run short; starts inside the last 60 days are dropped.
        starts = list(range(0, len(rows) - 24 * 60, 6))
        bull = [i for i in starts if day_state.get(rows[i][0] // 86400 - 1) == "bull_core"]
        pr = {"source": src, "hours": len(rows), "first_ts": rows[0][0], "last_ts": rows[-1][0], "cases": []}
        for lev in (5, 10, 20, 40, 100):
            for pyramid in (False, True):
                for mm in (0.005, 0.0125):
                    if lev * mm >= 1:
                        continue
                    for label, idx in (("all_hours", starts), ("bull_core_days", bull)):
                        res = [run(rows, i, lev, pyramid, mm, fee_bps=4.5, funding_apr=0.10) for i in idx]
                        s = summarise(res)
                        pr["cases"].append({"lev": lev, "pyramid": pyramid, "maint_margin": mm, "starts_from": label, **s})
                        print(f"{pair} {lev:>3}x {'pyramid' if pyramid else 'plain  '} mm={mm:.2%} {label:<15} "
                              f"reach+10% {s['p_target']:6.1%}  liquidated {s['p_liquidated']:6.1%}  "
                              f"avg $10 -> ${10 * s['mean_multiple']:6.2f}  median -> ${10 * s['median_multiple']:6.2f}  "
                              f"if it works -> ${10 * s['mean_multiple_when_target']:7.2f}", flush=True)
        out["pairs"][pair] = pr
    with open("/Users/chris/SchafferAI-data/claude_apex_pyramid/swing40x_results.json", "w") as f:
        json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
