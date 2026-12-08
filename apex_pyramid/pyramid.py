#!/usr/bin/env python3
"""APEX pyramid strategies, standard library only.

Two strategies on daily OHLC candles:

1. ``t20_intrabar_pyramid``: a line-for-line port of the October 2026 research pyramid
   (``APEX_v09_Cross_AI_Handoff/code/trading_backtest_v08.py`` + ``v09.classify_states``):
   bull_core gate, exposure ladder 1x -> 2.5x -> 4x, one add per +1 ATR, ATR trailing stops
   3.2 / 1.8 / 1.0. Kept so the October numbers can be reproduced exactly. Like the original,
   it charges trading fees only: no funding, no liquidation.

2. ``recycle_pyramid``: the owner's profit-recycling pyramid (CJ, 2026-12-08):
   "the strategy builds a position by selling leverage profits that are then reinvested for a
   larger position with a slightly higher margin limit, cash profits (not reinvested) are taken
   along the way. This is best started at the bottom of a bull run."
   Modelled as: enter at ``lev0`` when a bull gate turns on; whenever trading equity is up
   ``take_profit`` since the last rebalance, realise the profit, bank ``skim`` of it as cash that
   is never reinvested, put the rest back in as margin and raise the leverage limit by
   ``lev_step`` (capped at ``lev_max``). Exit on an ATR trailing stop or when the gate turns off.
   Unlike (1) it charges funding on borrowed money and models liquidation: if the day's low
   reaches the liquidation price before the stop, the trading equity is lost. Banked cash is kept.

Timing follows the October code: signals use data up to the close of day t-1 and act at the open
of day t. A stop or liquidation inside day t uses that day's low; a gap through either fills at
the open. Daily bars cannot show intraday order, so a day whose range covers both the stop and the
liquidation price is resolved in favour of whichever price is higher (reached first on the way down).

Research code. It never places orders and reads no keys.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
from typing import Iterable, Sequence

NAN = float("nan")
EPS = 1e-12
ANNUAL = 365


def _finite(x: float) -> bool:
    return x == x and x not in (float("inf"), float("-inf"))


# --------------------------------------------------------------------------- indicators (port of v06)

def sma(x: Sequence[float], n: int) -> list[float]:
    out = [NAN] * len(x)
    if n <= 0 or len(x) < n:
        return out
    s = sum(x[:n])
    out[n - 1] = s / n
    for i in range(n, len(x)):
        s += x[i] - x[i - n]
        out[i] = s / n
    return out


def smma(x: Sequence[float], n: int) -> list[float]:
    out = [NAN] * len(x)
    if len(x) < n:
        return out
    out[n - 1] = sum(x[:n]) / n
    for i in range(n, len(x)):
        out[i] = (out[i - 1] * (n - 1) + x[i]) / n
    return out


def true_range(h: Sequence[float], l: Sequence[float], c: Sequence[float]) -> list[float]:
    out = []
    for i in range(len(c)):
        pc = c[0] if i == 0 else c[i - 1]
        out.append(max(h[i] - l[i], abs(h[i] - pc), abs(l[i] - pc)))
    return out


def atr(h, l, c, n: int = 14) -> list[float]:
    return smma(true_range(h, l, c), n)


def rolling_std_returns(c: Sequence[float], n: int = 30, annual: int = ANNUAL) -> list[float]:
    lr = [NAN] + [math.log(c[i] / c[i - 1]) for i in range(1, len(c))]
    out = [NAN] * len(c)
    for i in range(n, len(c)):
        w = lr[i - n + 1:i + 1]
        m = sum(w) / n
        out[i] = math.sqrt(sum((v - m) ** 2 for v in w) / n) * math.sqrt(annual)
    return out


def choppiness(h, l, c, n: int = 14) -> list[float]:
    T = true_range(h, l, c)
    out = [NAN] * len(c)
    for i in range(n - 1, len(c)):
        hi = max(h[i - n + 1:i + 1])
        lo = min(l[i - n + 1:i + 1])
        den = max(hi - lo, EPS)
        out[i] = 100 * math.log10(max(sum(T[i - n + 1:i + 1]) / den, EPS)) / math.log10(n)
    return out


def momentum(c: Sequence[float], n: int) -> list[float]:
    out = [NAN] * len(c)
    for i in range(n, len(c)):
        out[i] = c[i] / c[i - n] - 1
    return out


def roll_max(x: Sequence[float], n: int) -> list[float]:
    out = [NAN] * len(x)
    for i in range(n - 1, len(x)):
        out[i] = max(x[i - n + 1:i + 1])
    return out


# --------------------------------------------------------------------------- regimes (port of v09)

STATE_ORDER = ("panic", "bull_core", "bull_volatile", "bear_trend", "recovery", "trend_up", "range_chop")


def classify_states(data: dict) -> tuple[list[str], dict]:
    c, h, l = data["close"], data["high"], data["low"]
    m50, m200 = sma(c, 50), sma(c, 200)
    mom30, mom90 = momentum(c, 30), momentum(c, 90)
    vol30 = rolling_std_returns(c, 30, ANNUAL)
    chop = choppiness(h, l, c, 14)
    mx30 = roll_max(c, 30)
    dd30 = [c[i] / max(mx30[i], EPS) - 1 if _finite(mx30[i]) else NAN for i in range(len(c))]
    state = []
    for i in range(len(c)):
        f = _finite
        rules = {
            "panic": f(m200[i]) and f(vol30[i]) and f(dd30[i]) and c[i] < m200[i] and dd30[i] < -.20 and vol30[i] >= 1.00,
            "bull_core": f(m200[i]) and f(m50[i]) and f(mom90[i]) and f(vol30[i]) and c[i] > m200[i] and m50[i] > m200[i] and mom90[i] > 0 and vol30[i] < 1.20,
            "bull_volatile": f(m200[i]) and f(m50[i]) and f(mom90[i]) and f(vol30[i]) and c[i] > m200[i] and m50[i] > m200[i] and mom90[i] > 0 and vol30[i] >= 1.20,
            "bear_trend": f(m200[i]) and f(m50[i]) and f(mom90[i]) and c[i] < m200[i] and m50[i] < m200[i] and mom90[i] < 0,
            "recovery": f(m200[i]) and f(m50[i]) and f(mom30[i]) and c[i] < m200[i] and c[i] > m50[i] and mom30[i] > 0,
            "trend_up": f(m200[i]) and f(mom90[i]) and f(chop[i]) and c[i] > m200[i] and mom90[i] > 0 and chop[i] < 55,
            "range_chop": f(chop[i]) and f(mom30[i]) and chop[i] >= 55 and abs(mom30[i]) < .15,
        }
        state.append(next((k for k in STATE_ORDER if rules[k]), "neutral"))
    feats = {"sma50": m50, "sma200": m200, "mom30": mom30, "mom90": mom90, "vol30": vol30, "chop14": chop, "dd30": dd30}
    return state, feats


def gate_from_states(state: Sequence[str], name: str) -> list[bool]:
    """Entry/hold gates. ``bull_core`` is the October gate. ``early_bull`` also admits the
    ``recovery`` and ``trend_up`` states, i.e. it can enter nearer the start of a bull run."""
    sets = {
        "bull_core": {"bull_core"},
        "bull_any": {"bull_core", "bull_volatile"},
        "early_bull": {"recovery", "trend_up", "bull_core", "bull_volatile"},
    }
    if name not in sets:
        raise ValueError(f"unknown gate {name!r}; choose from {sorted(sets)}")
    keep = sets[name]
    return [s in keep for s in state]


# --------------------------------------------------------------------------- statistics (port of v06.stats)

def stats(returns: Iterable[float], annual: int = ANNUAL) -> dict:
    r = [x for x in returns if _finite(x)]
    if len(r) < 2:
        return {}
    eq, peak, mdd = 1.0, 1.0, 0.0
    for x in r:
        eq *= max(1 + x, 1e-9)
        peak = max(peak, eq)
        mdd = max(mdd, 1 - eq / peak)
    years = len(r) / annual
    mean = sum(r) / len(r)
    sd = math.sqrt(sum((x - mean) ** 2 for x in r) / (len(r) - 1))
    neg = [min(x, 0.0) for x in r]
    nm = sum(neg) / len(neg)
    nsd = math.sqrt(sum((x - nm) ** 2 for x in neg) / (len(neg) - 1))
    return {
        "days": len(r),
        "cagr": eq ** (1 / max(years, EPS)) - 1,
        "sharpe": mean / sd * math.sqrt(annual) if sd > 0 else 0.0,
        "sortino": mean / nsd * math.sqrt(annual) if nsd > 0 else 0.0,
        "max_drawdown": mdd,
        "total_x": eq,
        "turnover_per_year": None,
        "win_day_rate": sum(1 for x in r if x > 0) / len(r),
        "ann_vol": sd * math.sqrt(annual),
    }


# --------------------------------------------------------------------------- strategy 1: October pyramid (port of v08)

def t20_intrabar_pyramid(data: dict, regime: Sequence[bool], stages=(1.0, 2.5, 4.0), trail_atrs=(3.2, 1.8, 1.0),
                         add_atr: float = 1.0, cost_bps: float = 25.0, A: Sequence[float] | None = None) -> dict:
    if len(stages) != len(trail_atrs):
        raise ValueError("stages/trail_atrs mismatch")
    o, h, l, c = data["open"], data["high"], data["low"], data["close"]
    n = len(c)
    A = A if A is not None else atr(h, l, c, 14)
    ret = [0.0] * n
    exp = [0.0] * n
    stage, add_ref, peak, stop = 0, NAN, NAN, NAN
    fee = cost_bps / 10000.0
    prev_close = c[0]
    for t in range(1, n):
        sig_prev = bool(regime[t - 1]) and _finite(A[t - 1])
        if not sig_prev:
            if stage > 0:
                ret[t] += stages[stage - 1] * (o[t] / prev_close - 1) - fee * stages[stage - 1]
            stage, add_ref, peak, stop = 0, NAN, NAN, NAN
            prev_close = c[t]
            continue
        old_stage = stage
        if stage == 0:
            stage, add_ref, peak = 1, c[t - 1], h[t - 1]
        else:
            ret[t] += stages[stage - 1] * (o[t] / prev_close - 1)
            if stage < len(stages) and c[t - 1] >= add_ref + add_atr * A[t - 1]:
                stage += 1
                add_ref = c[t - 1]
        if stage != old_stage:
            old_exp = stages[old_stage - 1] if old_stage else 0.0
            ret[t] -= fee * abs(stages[stage - 1] - old_exp)
        if _finite(peak):
            stop = max(stop if _finite(stop) else float("-inf"), peak - trail_atrs[stage - 1] * A[t - 1])
        exp[t] = stages[stage - 1]
        if _finite(stop) and o[t] <= stop:
            ret[t] -= fee * stages[stage - 1]
            stage, add_ref, peak, stop = 0, NAN, NAN, NAN
            exp[t] = 0
            prev_close = c[t]
            continue
        if _finite(stop) and l[t] <= stop:
            ret[t] += stages[stage - 1] * (stop / o[t] - 1)
            ret[t] -= fee * stages[stage - 1]
            stage, add_ref, peak, stop = 0, NAN, NAN, NAN
            exp[t] = 0
            prev_close = c[t]
            continue
        ret[t] += stages[stage - 1] * (c[t] / o[t] - 1)
        peak = max(peak, h[t]) if _finite(peak) else h[t]
        prev_close = c[t]
    return {"returns": ret, "exposure": exp}


# --------------------------------------------------------------------------- strategy 2: profit-recycling pyramid

DEFAULTS = {
    # Declared on 2026-12-08 before any result for this strategy was seen.
    "gate": "bull_core",
    "lev0": 2.0,          # starting leverage
    "lev_step": 0.25,     # "slightly higher margin limit" after each recycle
    "lev_max": 4.0,       # cap on the leverage limit
    "take_profit": 0.20,  # recycle when trading equity is up 20% since the last rebalance
    "skim": 0.25,         # share of each realised profit banked as cash, never reinvested
    "trail_atr": 3.2,     # trailing stop distance in ATRs (October stage-1 trail)
    "fee_bps": 25.0,      # per side, on traded notional (October central cost)
    "funding_apr": 0.10,  # yearly interest on borrowed money
    "maint_margin": 0.005,
}


def recycle_pyramid(data: dict, gate: Sequence[bool], *, lev0: float = 2.0, lev_step: float = 0.25,
                    lev_max: float = 4.0, take_profit: float = 0.20, skim: float = 0.25, trail_atr: float = 3.2,
                    fee_bps: float = 25.0, funding_apr: float = 0.10, maint_margin: float = 0.005,
                    capital: float = 1.0, A: Sequence[float] | None = None, start: int = 1,
                    log_events: bool = False) -> dict:
    o, h, l, c = data["open"], data["high"], data["low"], data["close"]
    n = len(c)
    A = A if A is not None else atr(h, l, c, 14)
    fee = fee_bps / 10000.0
    fday = funding_apr / ANNUAL
    cash, qty, bank = capital, 0.0, 0.0
    lev, base, peak, stop = 0.0, 0.0, NAN, NAN
    pending = False
    wealth = [capital] * n
    trading = [capital] * n
    leverage = [0.0] * n
    count = {"entries": 0, "recycles": 0, "stop_exits": 0, "gate_exits": 0, "liquidations": 0, "days_in_market": 0}
    paid = {"fees": 0.0, "funding": 0.0}
    events = []

    def log(t, kind, px, **kw):
        if log_events:
            events.append({"t": t, "ts": data["ts"][t] if "ts" in data else t, "event": kind, "px": px,
                           "qty": qty, "cash": cash, "bank": bank, "lev_limit": lev, **kw})

    def close_all(t, px, kind):
        nonlocal cash, qty, peak, stop, lev
        f = fee * qty * px
        cash += qty * px - f
        paid["fees"] += f
        qty = 0.0
        log(t, kind, px)
        peak, stop, lev = NAN, NAN, 0.0

    def liquidate(t, px):
        nonlocal cash, qty, peak, stop, lev
        count["liquidations"] += 1
        cash, qty = 0.0, 0.0          # isolated margin: the trading equity is lost, the bank is not
        log(t, "liquidation", px)
        peak, stop, lev = NAN, NAN, 0.0

    for t in range(max(start, 1), n):
        gate_prev = bool(gate[t - 1]) and _finite(A[t - 1])
        if qty > 0:
            eq_open = cash + qty * o[t]
            if eq_open <= maint_margin * qty * o[t]:
                liquidate(t, o[t])
            elif _finite(stop) and o[t] <= stop:
                count["stop_exits"] += 1
                close_all(t, o[t], "stop_gap")
            elif not gate_prev:
                count["gate_exits"] += 1
                close_all(t, o[t], "gate_exit")
            elif pending:
                profit = eq_open - base
                if profit > 0:
                    banked = skim * profit
                    cash -= banked
                    bank += banked
                    equity = eq_open - banked
                    lev = min(lev + lev_step, lev_max)
                    target = lev * equity / o[t]
                    dq = target - qty
                    f = fee * abs(dq) * o[t]
                    cash -= dq * o[t] + f
                    paid["fees"] += f
                    qty = target
                    base = cash + qty * o[t]
                    count["recycles"] += 1
                    log(t, "recycle", o[t], banked=banked)
        pending = False
        if qty == 0 and gate_prev and cash > capital * 1e-6:
            notional = lev0 * cash
            f = fee * notional
            qty = notional / o[t]
            cash = cash - notional - f
            paid["fees"] += f
            lev = lev0
            base = cash + qty * o[t]
            peak, stop = h[t - 1], NAN
            count["entries"] += 1
            log(t, "entry", o[t])
        if qty > 0:
            stop = max(stop if _finite(stop) else float("-inf"), peak - trail_atr * A[t - 1])
            p_liq = (-cash) / (qty * (1 - maint_margin)) if cash < 0 else float("-inf")
            if l[t] <= max(stop, p_liq):
                if stop >= p_liq:
                    count["stop_exits"] += 1
                    close_all(t, min(stop, o[t]), "stop")
                else:
                    liquidate(t, p_liq)
        if qty > 0:
            count["days_in_market"] += 1
            if cash < 0:
                f = -cash * fday
                cash -= f
                paid["funding"] += f
            peak = max(peak, h[t])
            if cash + qty * c[t] - base >= take_profit * base:
                pending = True
        trading[t] = cash + qty * c[t]
        wealth[t] = trading[t] + bank
        leverage[t] = (qty * c[t] / trading[t]) if qty > 0 and trading[t] > 0 else 0.0

    rets = [wealth[t] / wealth[t - 1] - 1 if wealth[t - 1] > 0 else 0.0 for t in range(max(start, 1), n)]
    s = stats(rets)
    s.update({
        "final_wealth_x": wealth[-1] / capital,
        "final_bank_x": bank / capital,
        "final_trading_x": trading[-1] / capital,
        "bank_share": bank / wealth[-1] if wealth[-1] > 0 else 0.0,
        **count, **{f"paid_{k}": v / capital for k, v in paid.items()},
        "max_leverage_seen": max(leverage) if leverage else 0.0,
    })
    out = {"stats": s, "wealth": wealth, "trading": trading, "leverage": leverage, "bank": bank,
           "state": {"qty": qty, "cash": cash, "lev_limit": lev, "stop": stop, "base": base, "pending_recycle": pending}}
    if log_events:
        out["events"] = events
    return out


# --------------------------------------------------------------------------- data

def load_sqlite(db: str, pair: str, interval: int = 1440, source: str = "coinbase") -> dict:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT ts, open, high, low, close, volume FROM candles WHERE source=? AND pair=? AND interval=? ORDER BY ts",
        (source, pair, interval)).fetchall()
    con.close()
    if not rows:
        raise SystemExit(f"no {source} candles for {pair} interval={interval} in {db}")
    cols = list(zip(*rows))
    return {"ts": [int(x) for x in cols[0]], "open": [float(x) for x in cols[1]], "high": [float(x) for x in cols[2]],
            "low": [float(x) for x in cols[3]], "close": [float(x) for x in cols[4]], "volume": [float(x) for x in cols[5]]}


# --------------------------------------------------------------------------- research runs

def reproduce_october(data: dict, costs=(6.0, 25.0, 85.0)) -> dict:
    state, _ = classify_states(data)
    A = atr(data["high"], data["low"], data["close"], 14)
    out = {}
    for cost in costs:
        core = t20_intrabar_pyramid(data, [s == "bull_core" for s in state], (1, 2.5, 4), (3.2, 1.8, 1.0), cost_bps=cost, A=A)
        bv = t20_intrabar_pyramid(data, [s == "bull_volatile" for s in state], (1, 2, 3), (3.2, 2.0, 1.2), cost_bps=cost, A=A)
        out[str(int(cost))] = {"pyramid_core_1_2.5_4": stats(core["returns"][1:]),
                               "pyramid_bullvol_1_2_3": stats(bv["returns"][1:])}
    return out


def leverage_sweep(data: dict, gates=("bull_core", "early_bull"), fee_grid=(6.0, 25.0),
                   lev0_grid=(1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 20.0, 50.0, 100.0), step_grid=(0.0, 0.25, 0.5),
                   max_add_grid=(0.0, 1.0, 2.0, 4.0), take_grid=(0.10, 0.20, 0.40), skim_grid=(0.0, 0.25, 0.5),
                   funding_apr=0.10) -> list[dict]:
    state, _ = classify_states(data)
    A = atr(data["high"], data["low"], data["close"], 14)
    rows = []
    for g in gates:
        gate = gate_from_states(state, g)
        for fee in fee_grid:
            for lev0 in lev0_grid:
                for step in step_grid:
                    for add in max_add_grid:
                        if step == 0.0 and add > 0:
                            continue
                        if step > 0 and add == 0:
                            continue
                        for tp in take_grid:
                            for sk in skim_grid:
                                r = recycle_pyramid(data, gate, lev0=lev0, lev_step=step, lev_max=lev0 + add,
                                                    take_profit=tp, skim=sk, fee_bps=fee, funding_apr=funding_apr, A=A)
                                s = r["stats"]
                                rows.append({"gate": g, "fee_bps": fee, "lev0": lev0, "lev_step": step,
                                             "lev_max": lev0 + add, "take_profit": tp, "skim": sk,
                                             **{k: s.get(k) for k in ("cagr", "max_drawdown", "sharpe", "final_wealth_x",
                                                                      "final_bank_x", "bank_share", "liquidations",
                                                                      "recycles", "entries", "max_leverage_seen")}})
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True, help="market sqlite with Coinbase daily candles")
    ap.add_argument("--pairs", default="BTC-USD,ETH-USD")
    ap.add_argument("--out", required=True)
    ap.add_argument("--what", choices=("reproduce", "default", "sweep", "all"), default="all")
    a = ap.parse_args(argv)
    res = {"db": a.db, "defaults": DEFAULTS, "pairs": {}}
    for pair in a.pairs.split(","):
        data = load_sqlite(a.db, pair)
        pr = {"days": len(data["close"]), "first_ts": data["ts"][0], "last_ts": data["ts"][-1]}
        if a.what in ("reproduce", "all"):
            pr["october_reproduction"] = reproduce_october(data)
        if a.what in ("default", "all"):
            state, _ = classify_states(data)
            d = dict(DEFAULTS)
            gate = gate_from_states(state, d.pop("gate"))
            pr["default"] = recycle_pyramid(data, gate, **d)["stats"]
        if a.what in ("sweep", "all"):
            pr["sweep"] = leverage_sweep(data)
        res["pairs"][pair] = pr
    with open(a.out, "w") as f:
        json.dump(res, f, indent=1, default=float)
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
