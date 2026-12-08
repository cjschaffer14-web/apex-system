# apex_pyramid: profit-recycling pyramid (research code)

Written by Claude (Claude Code cloud session) for CJ on 2026-12-08. Research code: nothing here places,
simulates for paper, or routes any order, and nothing reads keys.

## The request, verbatim and in order

1. "Can you edit my trading system?"
2. "can you see the gemini antigravity desktop app? ask permission to view and edit so you can work together"
3. "we need that pyramiding strategy"
4. Chose: "Oct research version (Recommended)"; Antigravity coordination: "Both"
5. "try to get even higher leverage"
6. "the strategy builds a position by selling leverage profits that are then reinvested for a larger position
   with a slighlty higher margin limit, cash profits (not reinvested) are taken along the way. This is best
   started at the bottom of a bull run"
7. "and provide a breif note without stopping on how the current architecture and platforms support this levered
   strategy. can we get 100x?"
8. "40x with a 10% swing can turn 10 into 50, and with pyramiding each 2.50 in profit can turn the 10 into 12.5x40
   and then 17.5x40 etc etc,"
9. "no paper trading holw fuck" / "no paper trading, zero paper trading" / "all live trading" /
   "confirm that there is no paper trading" / "delete all paper trading in apex so that never happens again"

A paper-trading Apps Script job was planned after item 4 and **cancelled after item 9, before anything was
deployed**. `apps_script/Strategy.js` is only the strategy rules ported to JavaScript; it has no ledger, sheet,
trigger or order code.

## Files

| File | What it is |
|---|---|
| `pyramid.py` | Standard-library Python. (1) Exact port of the October 2026 research pyramid (`APEX_v09_Cross_AI_Handoff/code`, v06/v08/v09). (2) `recycle_pyramid`: CJ's profit-recycling pyramid with skim to cash, leverage step-ups, funding and liquidation. (3) Leverage sweep. |
| `test_pyramid.py` | 9 tests: indicator, regime, pyramid and statistics equivalence with the October numpy code (on its synthetic fixture), plus behaviour tests (bank survives liquidation, funding only on borrowing, no lookahead, 100x liquidated by a normal day). |
| `apps_script/Strategy.js` | JavaScript port of the strategy rules. |
| `apps_script/make_fixture.py`, `apps_script/test_equivalence.js` | Check the JavaScript against the Python on 12 configurations (1x to 100x, two gates, mid-history start). Result 2026-12-08: all equal, largest difference 0. |
| `swing40x.py` | CJ's 40x example measured on hourly candles. The paths in it are those of the run on CJ's Mac. |

Run tests from the repository root: `python3 -m unittest apex_pyramid.test_pyramid`, then
`python3 -m apex_pyramid.apps_script.make_fixture > fixture.json && node apex_pyramid/apps_script/test_equivalence.js fixture.json`.

## Data

`market_2026-10-03.sqlite`, Coinbase candles, SHA-256 `ac53b123361e5de0f4aa00530cbe1c35286cfd3959224d4e2bf845f634267596`
(matches `APEX_v09_Cross_AI_Handoff/research/DATA_MANIFEST.json`). Daily BTC-USD 2015-07-20 to 2026-10-02
(4,093 rows), ETH-USD 2016-05-18 to 2026-10-02 (3,788 rows); hourly from 2017-01-01. It was read on CJ's Mac
(`~/Downloads/APEX System/APEX_v09_Cross_AI_Handoff/data/`), not committed here.

## Results (historical, in-sample, observed 2026-12-08 about 19:30-19:45 UTC)

**October reproduction.** All 12 stored v09 figures reproduce to 10 digits, e.g. BTC pyramid_core at 25 bps:
CAGR 59.99%, max drawdown 75.22%; ETH: CAGR 30.58%, max drawdown 93.25%.

**Profit-recycling pyramid, daily** (bull_core gate, 25 bps per side, funding 10%/yr, leverage limit +0.25 per
recycle up to start+2, recycle at +20% equity, 25% of each profit banked). Defaults were fixed before results:
start 2x, cap 4x. BTC full history: 12.2%/yr, max drawdown 47.8%, no liquidation. ETH: 33.8%/yr, max drawdown
55.9%. Start-year test (each 1 Jan, 2017 to 2024): BTC at 1-2x was positive in most start years; from 3x up most
start years ended in liquidation; 100x was liquidated in every start year for both coins. ETH's apparent edge at
high leverage comes only from the 2016-17 run: from any start year 2018 onward, ETH at 1.5x or more was flat or
negative.

**CJ's 40x example, hourly** (BTC, $10 margin, start every 6 hours 2017-2026, target +10%, 4.5 bps fees,
funding 10%/yr). Chance of reaching +10% before liquidation, and average result of $10:

| Leverage, profit re-added every $2.50 | 0.5% maintenance margin | 1.25% maintenance margin |
|---|---|---|
| 5x | 64.3%, $10.20 | 64.1%, $10.15 |
| 10x | 44.4%, $10.08 | 42.6%, $9.68 |
| 20x | 21.2%, $10.52 | 16.3%, $8.10 |
| 40x | 5.8%, $11.12 | 1.4%, $2.17 |
| 100x | 0.1%, $0.34 | not possible |

Plain 40x without re-adding: 19.8% (0.5%) or 14.0% (1.25%). The median outcome is $0 from 10x re-added upward.
ETH results are similar.

## Limits

In-sample history, one venue (Coinbase spot prices, not perpetual-futures prices), daily or hourly bars (the
order of the high and low inside a bar is unknown), assumed funding and maintenance margin, many parameters
tried. None of this is evidence of future profit.
