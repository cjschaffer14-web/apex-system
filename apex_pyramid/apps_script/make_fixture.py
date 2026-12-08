"""Writes the JS/Python equivalence fixture: October synthetic candles plus Python results.
Run from the repo root (needs numpy for the October synthetic generator):
  python3 -m apex_pyramid.apps_script.make_fixture > /tmp/fixture.json"""
import json, sys
from apex_pyramid import pyramid as P
from apex_pyramid.test_pyramid import _october_modules

v6, _, _ = _october_modules()
nd = v6.synthetic()
d = {k: [float(x) for x in nd[k]] for k in ("open", "high", "low", "close")}
d["ts"] = [int(x) for x in nd["ts"]]
state, _ = P.classify_states(d)
cases = []
for gate in ("bull_core", "early_bull"):
    g = P.gate_from_states(state, gate)
    for kw in (dict(), dict(lev0=1.0, lev_max=3.0), dict(lev0=5.0, lev_max=7.0, skim=0.5),
               dict(lev0=20.0, lev_max=22.0, fee_bps=6.0), dict(lev0=100.0, lev_max=100.0, lev_step=0.0),
               dict(lev0=3.0, lev_max=5.0, take_profit=0.1, start=2500, capital=10000.0)):
        args = {k: v for k, v in P.DEFAULTS.items() if k != "gate"}
        args.update(kw)
        r = P.recycle_pyramid(d, g, log_events=True, **args)
        cases.append({"gate": gate, "args": args, "stats": r["stats"], "wealth": r["wealth"],
                      "n_events": len(r["events"]), "state": r["state"]})
def _clean(x):
    if isinstance(x, float) and x != x:
        return None
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_clean(v) for v in x]
    return x


json.dump(_clean({"data": d, "states": state, "cases": cases}), sys.stdout, allow_nan=False)
