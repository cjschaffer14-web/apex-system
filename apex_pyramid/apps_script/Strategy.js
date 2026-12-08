/**
 * APEX profit-recycling pyramid: strategy core (no Google services used here).
 * Line-for-line port of apex_pyramid/pyramid.py (stdlib Python), checked against it by
 * apex_pyramid/apps_script/test_equivalence.js. Strategy rules only: nothing here places orders by itself.
 */
var PYR = (function () {
  var NAN = NaN, EPS = 1e-12, ANNUAL = 365;
  function fin(x) { return typeof x === 'number' && isFinite(x); }

  function sma(x, n) {
    var out = new Array(x.length).fill(NAN);
    if (n <= 0 || x.length < n) return out;
    var s = 0; for (var i = 0; i < n; i++) s += x[i];
    out[n - 1] = s / n;
    for (var j = n; j < x.length; j++) { s += x[j] - x[j - n]; out[j] = s / n; }
    return out;
  }
  function smma(x, n) {
    var out = new Array(x.length).fill(NAN);
    if (x.length < n) return out;
    var s = 0; for (var i = 0; i < n; i++) s += x[i];
    out[n - 1] = s / n;
    for (var j = n; j < x.length; j++) out[j] = (out[j - 1] * (n - 1) + x[j]) / n;
    return out;
  }
  function trueRange(h, l, c) {
    var out = [];
    for (var i = 0; i < c.length; i++) {
      var pc = i === 0 ? c[0] : c[i - 1];
      out.push(Math.max(h[i] - l[i], Math.abs(h[i] - pc), Math.abs(l[i] - pc)));
    }
    return out;
  }
  function atr(h, l, c, n) { return smma(trueRange(h, l, c), n || 14); }
  function sumRange(a, i0, i1) { var s = 0; for (var i = i0; i < i1; i++) s += a[i]; return s; }
  function rollingStdReturns(c, n, annual) {
    var lr = [NAN]; for (var i = 1; i < c.length; i++) lr.push(Math.log(c[i] / c[i - 1]));
    var out = new Array(c.length).fill(NAN);
    for (var t = n; t < c.length; t++) {
      var m = sumRange(lr, t - n + 1, t + 1) / n, v = 0;
      for (var k = t - n + 1; k < t + 1; k++) v += (lr[k] - m) * (lr[k] - m);
      out[t] = Math.sqrt(v / n) * Math.sqrt(annual);
    }
    return out;
  }
  function choppiness(h, l, c, n) {
    var T = trueRange(h, l, c), out = new Array(c.length).fill(NAN);
    for (var i = n - 1; i < c.length; i++) {
      var hi = -Infinity, lo = Infinity;
      for (var k = i - n + 1; k < i + 1; k++) { if (h[k] > hi) hi = h[k]; if (l[k] < lo) lo = l[k]; }
      var den = Math.max(hi - lo, EPS);
      out[i] = 100 * Math.log10(Math.max(sumRange(T, i - n + 1, i + 1) / den, EPS)) / Math.log10(n);
    }
    return out;
  }
  function momentum(c, n) { var o = new Array(c.length).fill(NAN); for (var i = n; i < c.length; i++) o[i] = c[i] / c[i - n] - 1; return o; }
  function rollMax(x, n) {
    var o = new Array(x.length).fill(NAN);
    for (var i = n - 1; i < x.length; i++) { var m = -Infinity; for (var k = i - n + 1; k < i + 1; k++) if (x[k] > m) m = x[k]; o[i] = m; }
    return o;
  }

  var STATE_ORDER = ['panic', 'bull_core', 'bull_volatile', 'bear_trend', 'recovery', 'trend_up', 'range_chop'];
  function classifyStates(d) {
    var c = d.close, h = d.high, l = d.low;
    var m50 = sma(c, 50), m200 = sma(c, 200), mom30 = momentum(c, 30), mom90 = momentum(c, 90);
    var vol30 = rollingStdReturns(c, 30, ANNUAL), chop = choppiness(h, l, c, 14), mx30 = rollMax(c, 30);
    var state = [];
    for (var i = 0; i < c.length; i++) {
      var dd30 = fin(mx30[i]) ? c[i] / Math.max(mx30[i], EPS) - 1 : NAN;
      var r = {
        panic: fin(m200[i]) && fin(vol30[i]) && fin(dd30) && c[i] < m200[i] && dd30 < -0.20 && vol30[i] >= 1.00,
        bull_core: fin(m200[i]) && fin(m50[i]) && fin(mom90[i]) && fin(vol30[i]) && c[i] > m200[i] && m50[i] > m200[i] && mom90[i] > 0 && vol30[i] < 1.20,
        bull_volatile: fin(m200[i]) && fin(m50[i]) && fin(mom90[i]) && fin(vol30[i]) && c[i] > m200[i] && m50[i] > m200[i] && mom90[i] > 0 && vol30[i] >= 1.20,
        bear_trend: fin(m200[i]) && fin(m50[i]) && fin(mom90[i]) && c[i] < m200[i] && m50[i] < m200[i] && mom90[i] < 0,
        recovery: fin(m200[i]) && fin(m50[i]) && fin(mom30[i]) && c[i] < m200[i] && c[i] > m50[i] && mom30[i] > 0,
        trend_up: fin(m200[i]) && fin(mom90[i]) && fin(chop[i]) && c[i] > m200[i] && mom90[i] > 0 && chop[i] < 55,
        range_chop: fin(chop[i]) && fin(mom30[i]) && chop[i] >= 55 && Math.abs(mom30[i]) < 0.15
      };
      var s = 'neutral';
      for (var k = 0; k < STATE_ORDER.length; k++) if (r[STATE_ORDER[k]]) { s = STATE_ORDER[k]; break; }
      state.push(s);
    }
    return { state: state, sma50: m50, sma200: m200, mom90: mom90, vol30: vol30 };
  }
  var GATES = { bull_core: ['bull_core'], bull_any: ['bull_core', 'bull_volatile'], early_bull: ['recovery', 'trend_up', 'bull_core', 'bull_volatile'] };
  function gateFromStates(state, name) {
    var keep = GATES[name]; if (!keep) throw new Error('unknown gate ' + name);
    return state.map(function (s) { return keep.indexOf(s) >= 0; });
  }

  function stats(returns, annual) {
    annual = annual || ANNUAL;
    var r = returns.filter(fin); if (r.length < 2) return {};
    var eq = 1, peak = 1, mdd = 0, i;
    for (i = 0; i < r.length; i++) { eq *= Math.max(1 + r[i], 1e-9); peak = Math.max(peak, eq); mdd = Math.max(mdd, 1 - eq / peak); }
    var years = r.length / annual, mean = sumRange(r, 0, r.length) / r.length, v = 0;
    for (i = 0; i < r.length; i++) v += (r[i] - mean) * (r[i] - mean);
    var sd = Math.sqrt(v / (r.length - 1));
    var neg = r.map(function (x) { return Math.min(x, 0); }), nm = sumRange(neg, 0, neg.length) / neg.length, nv = 0;
    for (i = 0; i < neg.length; i++) nv += (neg[i] - nm) * (neg[i] - nm);
    var nsd = Math.sqrt(nv / (neg.length - 1)), wins = 0;
    for (i = 0; i < r.length; i++) if (r[i] > 0) wins++;
    return { days: r.length, cagr: Math.pow(eq, 1 / Math.max(years, EPS)) - 1, sharpe: sd > 0 ? mean / sd * Math.sqrt(annual) : 0,
             sortino: nsd > 0 ? mean / nsd * Math.sqrt(annual) : 0, max_drawdown: mdd, total_x: eq,
             win_day_rate: wins / r.length, ann_vol: sd * Math.sqrt(annual) };
  }

  var DEFAULTS = { gate: 'bull_core', lev0: 2.0, lev_step: 0.25, lev_max: 4.0, take_profit: 0.20, skim: 0.25,
                   trail_atr: 3.2, fee_bps: 25.0, funding_apr: 0.10, maint_margin: 0.005 };

  /** Same rules as pyramid.recycle_pyramid. opt: DEFAULTS keys (minus gate) plus capital, start, A, log_events. */
  function recyclePyramid(d, gate, opt) {
    var p = {}; for (var k in DEFAULTS) p[k] = DEFAULTS[k]; for (var k2 in opt) p[k2] = opt[k2];
    var o = d.open, h = d.high, l = d.low, c = d.close, n = c.length;
    var A = p.A || atr(h, l, c, 14), capital = p.capital || 1.0, start = Math.max(p.start || 1, 1);
    var fee = p.fee_bps / 10000, fday = p.funding_apr / ANNUAL, mm = p.maint_margin;
    var cash = capital, qty = 0, bank = 0, lev = 0, base = 0, peak = NAN, stop = NAN, pending = false;
    var wealth = new Array(n).fill(capital), trading = new Array(n).fill(capital), leverage = new Array(n).fill(0);
    var cnt = { entries: 0, recycles: 0, stop_exits: 0, gate_exits: 0, liquidations: 0, days_in_market: 0 };
    var paid = { fees: 0, funding: 0 }, events = [];
    function log(t, kind, px, extra) {
      if (!p.log_events) return;
      var e = { t: t, ts: d.ts ? d.ts[t] : t, event: kind, px: px, qty: qty, cash: cash, bank: bank, lev_limit: lev };
      if (extra) for (var x in extra) e[x] = extra[x];
      events.push(e);
    }
    function closeAll(t, px, kind) { var f = fee * qty * px; cash += qty * px - f; paid.fees += f; qty = 0; log(t, kind, px); peak = NAN; stop = NAN; lev = 0; }
    function liquidate(t, px) { cnt.liquidations++; cash = 0; qty = 0; log(t, 'liquidation', px); peak = NAN; stop = NAN; lev = 0; }

    for (var t = start; t < n; t++) {
      var gatePrev = !!gate[t - 1] && fin(A[t - 1]);
      if (qty > 0) {
        var eqOpen = cash + qty * o[t];
        if (eqOpen <= mm * qty * o[t]) liquidate(t, o[t]);
        else if (fin(stop) && o[t] <= stop) { cnt.stop_exits++; closeAll(t, o[t], 'stop_gap'); }
        else if (!gatePrev) { cnt.gate_exits++; closeAll(t, o[t], 'gate_exit'); }
        else if (pending) {
          var profit = eqOpen - base;
          if (profit > 0) {
            var banked = p.skim * profit; cash -= banked; bank += banked;
            var equity = eqOpen - banked; lev = Math.min(lev + p.lev_step, p.lev_max);
            var target = lev * equity / o[t], dq = target - qty, f = fee * Math.abs(dq) * o[t];
            cash -= dq * o[t] + f; paid.fees += f; qty = target; base = cash + qty * o[t]; cnt.recycles++;
            log(t, 'recycle', o[t], { banked: banked });
          }
        }
      }
      pending = false;
      if (qty === 0 && gatePrev && cash > capital * 1e-6) {
        var notional = p.lev0 * cash, f2 = fee * notional;
        qty = notional / o[t]; cash = cash - notional - f2; paid.fees += f2; lev = p.lev0;
        base = cash + qty * o[t]; peak = h[t - 1]; stop = NAN; cnt.entries++; log(t, 'entry', o[t]);
      }
      if (qty > 0) {
        stop = Math.max(fin(stop) ? stop : -Infinity, peak - p.trail_atr * A[t - 1]);
        var pLiq = cash < 0 ? (-cash) / (qty * (1 - mm)) : -Infinity;
        if (l[t] <= Math.max(stop, pLiq)) {
          if (stop >= pLiq) { cnt.stop_exits++; closeAll(t, Math.min(stop, o[t]), 'stop'); }
          else liquidate(t, pLiq);
        }
      }
      if (qty > 0) {
        cnt.days_in_market++;
        if (cash < 0) { var fd = -cash * fday; cash -= fd; paid.funding += fd; }
        peak = Math.max(peak, h[t]);
        if (cash + qty * c[t] - base >= p.take_profit * base) pending = true;
      }
      trading[t] = cash + qty * c[t];
      wealth[t] = trading[t] + bank;
      leverage[t] = qty > 0 && trading[t] > 0 ? qty * c[t] / trading[t] : 0;
    }
    var rets = [];
    for (var u = start; u < n; u++) rets.push(wealth[u - 1] > 0 ? wealth[u] / wealth[u - 1] - 1 : 0);
    var s = stats(rets);
    s.final_wealth_x = wealth[n - 1] / capital; s.final_bank_x = bank / capital; s.final_trading_x = trading[n - 1] / capital;
    s.bank_share = wealth[n - 1] > 0 ? bank / wealth[n - 1] : 0;
    for (var ck in cnt) s[ck] = cnt[ck];
    s.paid_fees = paid.fees / capital; s.paid_funding = paid.funding / capital;
    s.max_leverage_seen = leverage.reduce(function (a, b) { return Math.max(a, b); }, 0);
    var out = { stats: s, wealth: wealth, trading: trading, leverage: leverage, bank: bank,
                state: { qty: qty, cash: cash, lev_limit: lev, stop: stop, base: base, pending_recycle: pending } };
    if (p.log_events) out.events = events;
    return out;
  }

  return { sma: sma, atr: atr, rollingStdReturns: rollingStdReturns, choppiness: choppiness, classifyStates: classifyStates,
           gateFromStates: gateFromStates, stats: stats, recyclePyramid: recyclePyramid, DEFAULTS: DEFAULTS };
})();

if (typeof module !== 'undefined') module.exports = PYR;
