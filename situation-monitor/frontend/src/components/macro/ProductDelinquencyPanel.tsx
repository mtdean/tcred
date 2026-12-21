// Delinquency by product — which household loans break, how much, and in
// what order (macrobot's `consumer_delinquency`: NY Fed Consumer Credit Panel
// flows into 30+/90+ day delinquency by loan type vs unemployment, real wages
// and collateral prices).

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { COLORS } from '../../lib/colors';
import type { MacroViews } from '../../lib/types';
import Panel from '../shared/Panel';
import TooltipShell from '../charts/TooltipShell';
import DocLink from './DocLink';
import { describeShock, stressDelinquency, type HouseholdScenario, type HouseholdShock } from '../../lib/householdScenario';

export interface DelinquencySensitivity {
  product: string; stage: 'early' | 'serious'; label: string; n: number; r2: number;
  mean_flow: number; level: number; beta_d_u: number; t_d_u: number;
  beta_d_rw: number | null; t_d_rw: number | null; rel_u_pct: number | null;
  beta_d_hpi?: number | null; beta_d_car?: number | null; usable?: boolean;
}
export interface DelinquencyStress {
  product: string; stage: 'early' | 'serious'; label: string; level: number; usable?: boolean;
  change_pp: number; stressed: number; change_rel_pct: number | null;
}
export interface DelinquencyOrdering {
  product: string; stage: 'early' | 'serious'; label: string; base: number;
  first_above: string | null; peak: number; peak_date: string; peak_multiple: number;
}
export interface ConsumerDelinquency {
  sensitivities: DelinquencySensitivity[];
  stress: DelinquencyStress[];
  ordering: DelinquencyOrdering[];
  stress_shock: Record<string, number>;
  bureau: Record<string, unknown>[] | null;
  units: string;
}

const head = (t: string) => (
  <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase', marginBottom: 4 }}>{t}</div>
);
const signed = (x: number, dp = 1, unit = '') => `${x >= 0 ? '+' : ''}${x.toFixed(dp)}${unit}`;
const axisTick = { fill: COLORS.textSecondary, fontSize: 10 };

// 2006-09: a row per product, a marker on the quarter its flow first ran 25%
// above its 2005 level, the peak multiple beside it.
function OrderingStrip({ rows }: { rows: DelinquencyOrdering[] }) {
  const pts = rows.filter((r) => r.first_above != null && r.product !== 'student');
  if (!pts.length) return null;
  const t = (d: string) => Date.parse(d);
  const lo = Date.parse('2006-01-01'); const hi = Date.parse('2010-01-01');
  const W = 640; const left = 130; const right = 90; const rowH = 26; const top = 22;
  const X = (d: string) => left + ((t(d) - lo) / (hi - lo)) * (W - left - right);
  const H = top + pts.length * rowH + 8;
  const years = ['2006', '2007', '2008', '2009', '2010'];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Order in which products deteriorated in 2006-09">
      {years.map((y) => (
        <g key={y}>
          <line x1={X(`${y}-01-01`)} x2={X(`${y}-01-01`)} y1={top - 6} y2={H - 4} stroke={COLORS.border} />
          <text x={X(`${y}-01-01`)} y={12} textAnchor="middle" fontSize={10} fill={COLORS.textSecondary}>{y}</text>
        </g>
      ))}
      {pts.map((r, i) => {
        const y = top + i * rowH + rowH / 2;
        const bad = r.peak_multiple >= 3;
        const c = bad ? COLORS.negative : r.peak_multiple >= 1.8 ? COLORS.accent : COLORS.chartSecondary;
        return (
          <g key={r.product}>
            <text x={left - 10} y={y + 4} textAnchor="end" fontSize={11} fill={COLORS.textPrimary}>{r.label}</text>
            <line x1={left} x2={W - right} y1={y} y2={y} stroke={COLORS.border} strokeDasharray="2 4" />
            <circle cx={X(r.first_above!)} cy={y} r={6} fill={c} />
            <text x={W - right + 8} y={y + 4} fontSize={11} fontWeight={bad ? 700 : 400} fill={c}>
              peak {r.peak_multiple.toFixed(1)}×
            </text>
            <title>{`${r.label}: first 25% above its 2005 level in ${r.first_above}; peaked at ${r.peak.toFixed(2)}% (${r.peak_multiple.toFixed(1)}× 2005) in ${r.peak_date}`}</title>
          </g>
        );
      })}
    </svg>
  );
}

export default function ProductDelinquencyPanel({ views, scenario }: {
  views: MacroViews;
  /** Shock to apply instead of the model's published default (the tab's scenario picker). */
  scenario?: HouseholdScenario;
}) {
  const cd = views.consumer_delinquency;
  const meth = views.methodology?.consumer_delinquency;
  if (!cd || !cd.sensitivities.length) {
    return (
      <Panel title="Delinquency by Product">
        <div className="muted" style={{ fontSize: 11 }}>No product delinquency data in this bundle — run macrobot&apos;s consumer_delinquency model.</div>
      </Panel>
    );
  }
  const serious = cd.sensitivities
    .filter((s) => s.stage === 'serious' && s.rel_u_pct != null)
    .sort((a, b) => (b.rel_u_pct ?? 0) - (a.rel_u_pct ?? 0));
  const stressRows = scenario ? stressDelinquency(cd.sensitivities, scenario.shock) : cd.stress;
  const stress = stressRows.filter((s) => s.stage === 'serious' && s.usable !== false)
    .sort((a, b) => (b.change_rel_pct ?? 0) - (a.change_rel_pct ?? 0));
  const ordering = cd.ordering.filter((o) => o.stage === 'serious')
    .sort((a, b) => (a.first_above ?? '9999').localeCompare(b.first_above ?? '9999'));
  const top = stress[0];
  const card = cd.sensitivities.find((s) => s.product === 'card' && s.stage === 'serious');
  const mort = cd.sensitivities.find((s) => s.product === 'mortgage' && s.stage === 'serious');
  const sh = scenario?.shock ?? (cd.stress_shock as Partial<HouseholdShock>);
  const shockText = describeShock({ d_u: sh.d_u ?? 0, d_rw: sh.d_rw ?? 0, d_hpi: sh.d_hpi ?? 0, d_car: sh.d_car ?? 0 });

  return (
    <Panel title="Delinquency by Product" subtitle={<>Which household loans break first and most when jobs and budgets tighten <DocLink m={meth} /></>}>
      <div className="stack">
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 10 }}>
          {[mort, card].filter(Boolean).map((s) => (
            <div key={s!.product} style={{ border: `1px solid ${COLORS.border}`, padding: '8px 12px', background: COLORS.bgPanel }}>
              {head(`${s!.label} · 90+ day flow`)}
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
                <span style={{ fontSize: 22, fontWeight: 700 }}>{s!.level.toFixed(2)}%</span>
                <span className="muted" style={{ fontSize: 10 }}>of balances, past 4 quarters</span>
              </div>
              <div className="muted" style={{ fontSize: 10 }}>{signed(s!.beta_d_u, 2, 'pp')} per +1pp unemployment (t {s!.t_d_u.toFixed(1)})</div>
            </div>
          ))}
          {top && (
            <div style={{ border: `1px solid ${COLORS.borderBright}`, padding: '8px 12px', background: COLORS.bgPanel }}>
              {head('Hit hardest under stress')}
              <div style={{ fontSize: 22, fontWeight: 700, color: COLORS.negative }}>{top.label}</div>
              <div className="muted" style={{ fontSize: 10 }}>
                90+ flow {top.level.toFixed(2)}% → {top.stressed.toFixed(2)}% ({signed(top.change_rel_pct ?? 0, 0, '%')}) under {scenario?.label ?? 'the stress'}: {shockText}
              </div>
            </div>
          )}
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: 14 }}>
          <div>
            {head('Rise in the 90+ flow per +1pp unemployment · % of its normal level')}
            <ResponsiveContainer width="100%" height={210}>
              <BarChart data={serious} layout="vertical" margin={{ top: 4, right: 24, bottom: 0, left: 8 }}>
                <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" horizontal={false} />
                <XAxis type="number" tick={axisTick} stroke={COLORS.border} tickFormatter={(v: number) => `${v}%`} />
                <YAxis type="category" dataKey="label" tick={axisTick} stroke={COLORS.border} width={104} />
                <Tooltip cursor={{ fill: COLORS.border }} content={({ active, payload }) => {
                  const s = payload?.[0]?.payload as DelinquencySensitivity | undefined;
                  return active && s ? (
                    <TooltipShell title={s.label}>
                      <div>{signed(s.beta_d_u, 2, 'pp')} per +1pp unemployment (t {s.t_d_u.toFixed(1)})</div>
                      <div>= {signed(s.rel_u_pct ?? 0, 0, '%')} of its {s.mean_flow.toFixed(2)}% average flow</div>
                      {s.beta_d_rw != null && <div>real wages: {signed(s.beta_d_rw, 2, 'pp')} per +1% (t {(s.t_d_rw ?? 0).toFixed(1)})</div>}
                    </TooltipShell>
                  ) : null;
                }} />
                <Bar dataKey="rel_u_pct" isAnimationActive={false}>
                  {serious.map((s) => (
                    <Cell key={s.product} fill={Math.abs(s.t_d_u) >= 2 ? COLORS.accent : COLORS.textDim} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
            <div className="muted" style={{ fontSize: 9 }}>Grey bars: not statistically significant (|t| &lt; 2).</div>
          </div>

          <div>
            {head('2006-09: when each product first ran 25% above its 2005 level')}
            <OrderingStrip rows={ordering} />
            <div className="muted" style={{ fontSize: 9 }}>
              Mortgages and HELOCs broke first and worst, cards last: the &quot;changing pecking order&quot; (Andersson et al. 2013).
            </div>
          </div>
        </div>

        <div>
          {head('90+ day flow now and under the stress scenario · % of balances over 4 quarters')}
          <ResponsiveContainer width="100%" height={200}>
            <BarChart data={stress} margin={{ top: 6, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" vertical={false} />
              <XAxis dataKey="label" tick={axisTick} stroke={COLORS.border} interval={0} />
              <YAxis tick={axisTick} stroke={COLORS.border} width={34} tickFormatter={(v: number) => `${v}%`} />
              <Tooltip cursor={{ fill: COLORS.border }} content={({ active, payload }) => {
                const s = payload?.[0]?.payload as DelinquencyStress | undefined;
                return active && s ? (
                  <TooltipShell title={s.label}>
                    <div>now {s.level.toFixed(2)}% → stressed {s.stressed.toFixed(2)}%</div>
                    <div>{signed(s.change_pp, 2, 'pp')} ({signed(s.change_rel_pct ?? 0, 0, '%')})</div>
                  </TooltipShell>
                ) : null;
              }} />
              <Bar dataKey="level" name="Now" fill={COLORS.chartSecondary} isAnimationActive={false} />
              <Bar dataKey="stressed" name="Stressed" fill={COLORS.negative} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
          <div className="muted" style={{ fontSize: 9 }}>
            <span style={{ color: COLORS.chartSecondary }}>■</span> now · <span style={{ color: COLORS.negative }}>■</span> stressed ({shockText})
          </div>
        </div>

        <div className="muted" style={{ fontSize: 10, border: `1px solid ${COLORS.border}`, padding: '6px 10px', background: COLORS.bgPanel, lineHeight: 1.5 }}>
          NY Fed Consumer Credit Panel flows, 2003-2026, 4-quarter changes; 2020-21 forbearance left out.
          The sample has one housing bust, so the mortgage response to unemployment also carries the 2008 house-price fall and likely overstates a downturn in which home prices hold.
          The real-wage squeeze shows no significant effect on any product in these aggregates.
          Student loans have no usable relationship with the economy here (federal reporting paused 2020–25) and are left out of the stress.
          {cd.bureau ? ` Desk bureau sensitivities loaded: ${cd.bureau.length} rows.` : ' Consumer-level bureau results will replace these once the work files arrive.'}
        </div>
      </div>
    </Panel>
  );
}
