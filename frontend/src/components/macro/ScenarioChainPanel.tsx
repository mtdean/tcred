// Scenario chain — macrobot `synthesis.scenario_link`.
//
// Each library scenario run through every linked model on one set of drivers
// (unemployment, policy, real wages, home / used-car / CRE prices), so a
// "recession" means the same thing for delinquency, spending, CRE and coverage.
// A heat grid: rows = scenarios, columns = model outputs, colour = how far the
// scenario moves each output from the baseline (red = worse for credit).

import { COLORS } from '../../lib/colors';
import type { MacroViews } from '../../lib/types';
import Panel from '../shared/Panel';

export interface LinkedScenario {
  name: string;
  label: string;
  drivers: Record<string, number>;
  unemployment: { now: number; baseline_12m: number; scenario_12m: number } | null;
  delinquency: { product: string; stage: string; level: number; change_pp: number; stressed: number; change_rel_pct: number | null }[] | null;
  spending: { group: string; change_pct: number }[] | null;
  cre: { now: number; baseline_4q: number; scenario_4q: number } | null;
  coverage: { class: string; icr: number; stressed: number }[] | null;
  losses: Record<string, number | null>;
}

interface Col {
  key: string;
  label: string;
  sub: string;
  value: (l: LinkedScenario) => number | null;
  fmt: (v: number) => string;
  worseIfHigher: boolean;
  scale: number;            // change that reads as full colour
}

const pct = (d = 2) => (v: number) => `${v.toFixed(d)}%`;
const signedPct = (v: number) => `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`;
const signedPp = (v: number) => `${v >= 0 ? '+' : ''}${v.toFixed(2)}pp`;
const times = (v: number) => `${v.toFixed(2)}x`;
const dq = (product: string) => (l: LinkedScenario) =>
  l.delinquency?.find((r) => r.product === product && r.stage === 'serious')?.stressed ?? null;
const sp = (group: string) => (l: LinkedScenario) => l.spending?.find((r) => r.group === group)?.change_pct ?? null;
const cov = (cls: string) => (l: LinkedScenario) => l.coverage?.find((r) => r.class === cls)?.stressed ?? null;

const COLS: Col[] = [
  { key: 'u', label: 'Unemployment', sub: 'in 12m', value: (l) => l.unemployment?.scenario_12m ?? null, fmt: pct(1), worseIfHigher: true, scale: 2 },
  { key: 'card', label: 'Card 90+', sub: 'flow, 12m', value: dq('card'), fmt: pct(), worseIfHigher: true, scale: 1.5 },
  { key: 'mort', label: 'Mortgage 90+', sub: 'flow, 12m', value: dq('mortgage'), fmt: pct(), worseIfHigher: true, scale: 1.5 },
  { key: 'auto', label: 'Auto 90+', sub: 'flow, 12m', value: dq('auto'), fmt: pct(), worseIfHigher: true, scale: 0.5 },
  { key: 'disc', label: 'Discretionary', sub: 'real spend', value: sp('discretionary'), fmt: signedPct, worseIfHigher: false, scale: 4 },
  { key: 'ess', label: 'Essentials', sub: 'real spend', value: sp('essential'), fmt: signedPct, worseIfHigher: false, scale: 4 },
  { key: 'cre', label: 'CRE delinq.', sub: 'banks, 4q', value: (l) => l.cre?.scenario_4q ?? null, fmt: pct(), worseIfHigher: true, scale: 1 },
  { key: 'mm', label: 'Mid-mkt ICR', sub: '$50M–1B', value: cov('MM'), fmt: times, worseIfHigher: false, scale: 1 },
  { key: 'big', label: '$5B+ ICR', sub: 'largest firms', value: cov('10'), fmt: times, worseIfHigher: false, scale: 1 },
  { key: 'hy', label: 'HY OAS', sub: 'change', value: (l) => l.losses.hy_oas_pp ?? null, fmt: signedPp, worseIfHigher: true, scale: 4 },
  { key: 'corp', label: 'C&I losses', sub: 'change, 4q', value: (l) => l.losses.corp_loss_pp ?? null, fmt: signedPp, worseIfHigher: true, scale: 0.5 },
];

function driverLine(d: Record<string, number>): string {
  const parts: string[] = [];
  const add = (k: string, label: string, unit: string, dp = 1) => {
    const v = d[k];
    if (v != null && Math.abs(v) >= 0.05) parts.push(`${label} ${v >= 0 ? '+' : ''}${v.toFixed(dp)}${unit}`);
  };
  add('unrate_pp', 'unemployment', 'pp', 2);
  add('policy_bp', 'policy', 'bp', 0);
  add('real_wage_pct', 'real wages', '%');
  add('home_price_pct', 'home prices', '%');
  add('cre_price_pct', 'CRE prices', '%');
  add('sloos', 'bank tightening', '', 0);
  add('ebitda_pct', 'EBITDA', '%');
  return parts.length ? parts.join(' · ') : 'no shock';
}

export default function ScenarioChainPanel({ views }: { views: MacroViews }) {
  const rows = (views.scenarios ?? []).filter((s) => s.linked);
  if (!rows.length) return null;
  const base = rows.find((s) => s.name === 'baseline')?.linked ?? null;
  const baseVal = new Map(COLS.map((c) => [c.key, base ? c.value(base) : null]));

  return (
    <Panel title="Scenario Chain"
      subtitle="Each scenario through every model on the same drivers · colour = change from baseline, red = worse for credit">
      <div style={{ overflowX: 'auto' }}>
        <div style={{ display: 'grid', gridTemplateColumns: `minmax(200px, 1.6fr) repeat(${COLS.length}, minmax(74px, 1fr))`, gap: 2, minWidth: 1000 }}>
          <span />
          {COLS.map((c) => (
            <div key={c.key} style={{ textAlign: 'center', alignSelf: 'end', paddingBottom: 4 }}>
              <div style={{ fontSize: 10, color: COLORS.textPrimary }}>{c.label}</div>
              <div className="muted" style={{ fontSize: 8, letterSpacing: '0.06em', textTransform: 'uppercase' }}>{c.sub}</div>
            </div>
          ))}
          {rows.map((s) => {
            const l = s.linked!;
            return (
              <div key={s.name} style={{ display: 'contents' }}>
                <div style={{ padding: '4px 6px', borderBottom: `1px solid ${COLORS.border}` }}>
                  <div style={{ fontSize: 11, color: COLORS.textPrimary, fontWeight: s.name === 'baseline' ? 400 : 600 }}>{s.label}</div>
                  <div className="muted" style={{ fontSize: 9, lineHeight: 1.35 }}>{driverLine(l.drivers)}</div>
                </div>
                {COLS.map((c) => {
                  const v = c.value(l);
                  const b = baseVal.get(c.key);
                  if (v == null) return <div key={c.key} style={{ borderBottom: `1px solid ${COLORS.border}` }} />;
                  const diff = b == null ? 0 : v - b;
                  const bad = c.worseIfHigher ? diff > 0 : diff < 0;
                  const strength = Math.min(Math.abs(diff) / c.scale, 1);
                  const tone = bad ? COLORS.negative : COLORS.positive;
                  return (
                    <div key={c.key}
                      title={`${s.label} · ${c.label}: ${c.fmt(v)}${b != null && s.name !== 'baseline' ? ` (baseline ${c.fmt(b)})` : ''}`}
                      style={{ textAlign: 'center', padding: '6px 2px', fontVariantNumeric: 'tabular-nums', alignSelf: 'stretch',
                        borderBottom: `1px solid ${COLORS.border}`,
                        background: s.name === 'baseline' || strength < 0.02 ? COLORS.bgPanel
                          : `color-mix(in srgb, ${tone} ${Math.round(strength * 45)}%, ${COLORS.bgPanel})` }}>
                      <div style={{ fontSize: 12, fontWeight: 700, color: COLORS.textPrimary }}>{c.fmt(v)}</div>
                    </div>
                  );
                })}
              </div>
            );
          })}
        </div>
      </div>
      <div className="muted" style={{ fontSize: 10, marginTop: 8, lineHeight: 1.5 }}>
        Every model sees the same unemployment, policy-rate and price moves, each starting from its own baseline over the next 12 months.
        Real wages fall by half of any inflation surprise (an assumption). Coverage re-prices interest by each size class&apos;s one-year pass-through, so a Fed cut in a recession partly offsets the earnings hit.
        The sliders above cover the original chain only; these columns come from the scenario library.
      </div>
    </Panel>
  );
}
