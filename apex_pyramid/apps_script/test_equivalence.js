// node apex_pyramid/apps_script/test_equivalence.js /tmp/fixture.json
const fs = require('fs');
const PYR = require('./Strategy.js');
const fx = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
let fails = 0;
const close = (a, b, tol) => (Number.isNaN(a) && Number.isNaN(b)) || Math.abs(a - b) <= tol * Math.max(1, Math.abs(a), Math.abs(b));
const st = PYR.classifyStates(fx.data).state;
const stateMismatch = st.filter((s, i) => s !== fx.states[i]).length;
if (stateMismatch) { fails++; console.log('state mismatches:', stateMismatch); }
for (const c of fx.cases) {
  const g = PYR.gateFromStates(st, c.gate);
  const r = PYR.recyclePyramid(fx.data, g, Object.assign({ log_events: true }, c.args));
  let worst = 0;
  c.wealth.forEach((w, i) => { const d = Math.abs(w - r.wealth[i]) / Math.max(1, Math.abs(w)); if (d > worst) worst = d; });
  const keys = ['cagr', 'max_drawdown', 'sharpe', 'final_wealth_x', 'final_bank_x', 'liquidations', 'recycles', 'entries', 'paid_funding'];
  const bad = keys.filter(k => !close(c.stats[k], r.stats[k], 1e-9));
  const ok = worst < 1e-9 && bad.length === 0 && r.events.length === c.n_events;
  if (!ok) fails++;
  console.log((ok ? 'OK  ' : 'FAIL') + ` gate=${c.gate} lev0=${c.args.lev0} start=${c.args.start || 1} worst_rel_diff=${worst.toExponential(2)} cagr=${(100 * r.stats.cagr).toFixed(2)}% liq=${r.stats.liquidations} events=${r.events.length}/${c.n_events} ${bad.join(',')}`);
}
console.log(fails ? `${fails} FAILED` : 'all equal');
process.exit(fails ? 1 : 0);
