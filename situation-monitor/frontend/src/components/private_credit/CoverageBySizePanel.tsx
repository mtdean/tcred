// Interest Coverage by Firm Size — macrobot `corporate_coverage`.
//
// Census Quarterly Financial Report (manufacturing, by asset size): EBITDA /
// interest, rate paid and bank-loan share per size class, a $50M–1B
// middle-market aggregate, coverage under a rate + earnings stress, and how much
// of a T-bill move each class passes into its interest bill within a year.

import { useQuery } from '@tanstack/react-query';
import { yearTicks } from '../../lib/utils';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { getMacroViews } from '../../lib/api';
import { COLORS } from '../../lib/colors';
import Panel from '../shared/Panel';
import LoadingCursor from '../shared/LoadingCursor';
import TooltipShell from '../charts/TooltipShell';
import DocLink from '../macro/DocLink';

export interface CoverageClass {
  class: string; label: string; quarter: string; icr: number; icr_year_ago: number | null;
  leverage: number; rate_pct: number; bank_share: number; beta: number | null; beta_t: number | null;
}
export interface CoverageScenario {
  class: string; label: string; rate_shock_pp: number; ebitda_shock_pct: number; icr: number;
}
export interface CorporateCoverage {
  latest: CoverageClass[];
  scenarios: CoverageScenario[];
  history: Record<string, { quarter: string; icr: number; rate_pct: number }[]>;
  weak_icr: number;
  stress: { rate_pp: number; ebitda_pct: number };
  units: string;
}

const SIZE_ORDER = ['01', '02', '03', '06', '07', '08', '09', '10'];
const SHORT: Record<string, string> = {
  '01': '<$10M', '02': '$10–25M', '03': '$25–50M', '06': '$50–100M', '07': '$100–250M',
  '08': '$250M–1B', '09': '$1–5B', '10': '$5B+',
};
const MM = new Set(['06', '07', '08']);
const x = (v: number | null | undefined, d = 1) => (v == null ? '—' : `${v.toFixed(d)}x`);
const signed = (v: number, d = 1, u = '') => `${v >= 0 ? '+' : ''}${v.toFixed(d)}${u}`;
const axisTick = { fill: COLORS.textSecondary, fontSize: 10 };
const head = (t: string) => (
  <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase', marginBottom: 4 }}>{t}</div>
);

function Tile({ label, value, sub, color }: { label: string; value: string; sub?: string; color?: string }) {
  return (
    <div style={{ border: `1px solid ${COLORS.border}`, padding: '8px 12px', flex: '1 1 160px', background: COLORS.bgPanel }}>
      <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase' }}>{label}</div>
      <div style={{ fontSize: 20, fontWeight: 700, marginTop: 2, color: color ?? COLORS.textPrimary }}>{value}</div>
      {sub && <div className="muted" style={{ fontSize: 10, marginTop: 2 }}>{sub}</div>}
    </div>
  );
}

const icrColor = (v: number, weak: number) => (v < weak ? COLORS.negative : v < 2 * weak ? COLORS.accent : COLORS.textPrimary);

export default function CoverageBySizePanel() {
  const { data, isLoading } = useQuery({
    queryKey: ['macroViews'],
    queryFn: () => getMacroViews().then((r) => r.data),
    staleTime: 15 * 60_000,
  });
  if (isLoading) return <Panel title="Interest Coverage by Firm Size"><LoadingCursor /></Panel>;
  const cc = data?.corporate_coverage;
  const meth = data?.methodology?.corporate_coverage;
  if (!cc || !cc.latest.length) {
    return (
      <Panel title="Interest Coverage by Firm Size">
        <div className="muted" style={{ fontSize: 11 }}>No coverage data in this bundle — run macrobot&apos;s corporate_coverage model.</div>
      </Panel>
    );
  }
  const by = new Map(cc.latest.map((r) => [r.class, r]));
  const mm = by.get('MM');
  const big = by.get('10');
  const { rate_pp, ebitda_pct } = cc.stress;
  const stressed = new Map(cc.scenarios
    .filter((s) => s.rate_shock_pp === rate_pp && s.ebitda_shock_pct === ebitda_pct)
    .map((s) => [s.class, s.icr]));
  const bars = SIZE_ORDER.filter((c) => by.has(c)).map((c) => ({
    cls: c, name: SHORT[c], now: by.get(c)!.icr, stressed: stressed.get(c) ?? null,
    beta: by.get(c)!.beta, bank: by.get(c)!.bank_share, rate: by.get(c)!.rate_pct, lev: by.get(c)!.leverage,
  }));
  const hist = (cc.history.MM ?? []).map((p, i) => ({
    quarter: p.quarter, mm: p.icr, big: cc.history['10']?.[i]?.icr ?? null, all: cc.history['11']?.[i]?.icr ?? null,
  }));
  const quarter = mm?.quarter ?? cc.latest[0].quarter;

  return (
    <Panel title="Interest Coverage by Firm Size"
      subtitle={<>Census QFR manufacturing corporations · {quarter.slice(0, 7)} · how mid-sized, bank-funded borrowers carry their debt <DocLink m={meth} /></>}>
      <div className="stack">
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
          {mm && (
            <Tile label="Middle market ($50M–1B) coverage" value={x(mm.icr, 2)} color={icrColor(mm.icr, cc.weak_icr)}
              sub={`EBITDA / interest · ${mm.icr_year_ago != null ? `${x(mm.icr_year_ago, 2)} a year ago` : ''}`} />
          )}
          {mm && (
            <Tile label="Rate paid on debt · middle market" value={`${mm.rate_pct.toFixed(2)}%`}
              sub={`${(mm.bank_share * 100).toFixed(0)}% bank loans · leverage ${x(mm.leverage)}`} />
          )}
          {mm && stressed.has('MM') && (
            <Tile label={`Stressed coverage · rates ${signed(rate_pp, 0, 'pp')}, EBITDA ${signed(ebitda_pct, 0, '%')}`}
              value={x(stressed.get('MM'), 2)} color={icrColor(stressed.get('MM')!, cc.weak_icr)}
              sub="one-year pass-through of the rate move" />
          )}
          {big && (
            <Tile label="Largest firms ($5B+) for comparison" value={x(big.icr, 2)}
              sub={`rate paid ${big.rate_pct.toFixed(2)}% · ${(big.bank_share * 100).toFixed(0)}% bank loans`} />
          )}
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: 14 }}>
          <div>
            {head(`Coverage by asset size · now vs stressed (rates ${signed(rate_pp, 0, 'pp')}, EBITDA ${signed(ebitda_pct, 0, '%')})`)}
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={bars} margin={{ top: 6, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" vertical={false} />
                <XAxis dataKey="name" tick={{ ...axisTick, fontSize: 9 }} stroke={COLORS.border} interval={0} />
                <YAxis tick={axisTick} stroke={COLORS.border} width={32} tickFormatter={(v: number) => `${v}x`} />
                <ReferenceLine y={cc.weak_icr} stroke={COLORS.negative} strokeDasharray="4 3"
                  label={{ value: `${cc.weak_icr}x thin`, fill: COLORS.negative, fontSize: 9, position: 'insideTopRight' }} />
                <Tooltip cursor={{ fill: COLORS.border }} content={({ active, payload }) => {
                  const b = payload?.[0]?.payload as (typeof bars)[number] | undefined;
                  return active && b ? (
                    <TooltipShell title={`${b.name} assets`}>
                      <div>coverage now {x(b.now, 2)} → stressed {x(b.stressed, 2)}</div>
                      <div>rate paid {b.rate.toFixed(2)}% · leverage {x(b.lev)} · {(b.bank * 100).toFixed(0)}% bank loans</div>
                    </TooltipShell>
                  ) : null;
                }} />
                <Bar dataKey="now" name="Now" isAnimationActive={false}>
                  {bars.map((b) => <Cell key={b.cls} fill={MM.has(b.cls) ? COLORS.accent : COLORS.chartSecondary} />)}
                </Bar>
                <Bar dataKey="stressed" name="Stressed" fill={COLORS.negative} fillOpacity={0.75} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
            <div className="muted" style={{ fontSize: 9 }}>
              <span style={{ color: COLORS.accent }}>■</span> middle market · <span style={{ color: COLORS.chartSecondary }}>■</span> other sizes · <span style={{ color: COLORS.negative }}>■</span> stressed
            </div>
          </div>

          <div>
            {head('Share of a T-bill move that reaches the interest bill within a year')}
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={bars} margin={{ top: 6, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" vertical={false} />
                <XAxis dataKey="name" tick={{ ...axisTick, fontSize: 9 }} stroke={COLORS.border} interval={0} />
                <YAxis tick={axisTick} stroke={COLORS.border} width={32} domain={[0, 'auto']} tickFormatter={(v: number) => v.toFixed(1)} />
                <Tooltip cursor={{ fill: COLORS.border }} content={({ active, payload }) => {
                  const b = payload?.[0]?.payload as (typeof bars)[number] | undefined;
                  return active && b ? (
                    <TooltipShell title={`${b.name} assets`}>
                      <div>pass-through {b.beta == null ? '—' : b.beta.toFixed(2)} of a 1pp T-bill move</div>
                      <div>{(b.bank * 100).toFixed(0)}% of debt is bank loans</div>
                    </TooltipShell>
                  ) : null;
                }} />
                <Bar dataKey="beta" isAnimationActive={false}>
                  {bars.map((b) => (
                    <Cell key={b.cls} fill={COLORS.chartSecondary} fillOpacity={0.35 + 0.65 * Math.min(b.bank / 0.7, 1)} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
            <div className="muted" style={{ fontSize: 9 }}>
              Darker = more bank (floating-rate) debt. Firms under $1B borrow mostly from banks and feel rate moves about twice as fast as $5B+ firms.
            </div>
          </div>
        </div>

        {hist.length > 1 && (
          <div>
            {head('Coverage history · EBITDA / interest, trailing 4 quarters')}
            <ResponsiveContainer width="100%" height={180}>
              <LineChart data={hist} margin={{ top: 6, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
                <XAxis dataKey="quarter" tick={axisTick} stroke={COLORS.border} ticks={yearTicks(hist.map((r) => r.quarter))} interval={0} tickFormatter={(d: string) => d.slice(0, 4)} />
                <YAxis tick={axisTick} stroke={COLORS.border} width={32} tickFormatter={(v: number) => `${v}x`} domain={['auto', 'auto']} />
                <ReferenceLine y={cc.weak_icr} stroke={COLORS.negative} strokeDasharray="4 3" />
                <Tooltip content={({ active, payload, label }) =>
                  active && payload?.length ? (
                    <TooltipShell title={label}>
                      {payload.map((p) => (
                        <div key={String(p.dataKey)} style={{ color: p.color }}>{p.name}: {x(Number(p.value), 2)}</div>
                      ))}
                    </TooltipShell>
                  ) : null} />
                <Line dataKey="mm" name="Middle market" stroke={COLORS.accent} strokeWidth={1.8} dot={false} isAnimationActive={false} />
                <Line dataKey="big" name="$5B+" stroke={COLORS.chartSecondary} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
                <Line dataKey="all" name="All sizes" stroke={COLORS.textSecondary} strokeDasharray="2 3" dot={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
            <div className="muted" style={{ fontSize: 9 }}>
              <span style={{ color: COLORS.accent }}>━</span> middle market · <span style={{ color: COLORS.chartSecondary }}>╌</span> $5B+ · <span style={{ color: COLORS.textSecondary }}>┄</span> all sizes
            </div>
          </div>
        )}

        <div className="muted" style={{ fontSize: 10, border: `1px solid ${COLORS.border}`, padding: '6px 10px', background: COLORS.bgPanel, lineHeight: 1.5 }}>
          Manufacturing only (the QFR&apos;s size detail covers manufacturing). Each class is a ratio of sums, so its biggest firms dominate and the weak tail inside a class is not visible.
          Small firms&apos; high coverage partly reflects owner-financed companies with little debt. The stress re-prices interest by each class&apos;s one-year pass-through; fixed-rate debt passes through more as it rolls over.
        </div>
      </div>
    </Panel>
  );
}
