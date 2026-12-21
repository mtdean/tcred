// Commercial Real Estate — macrobot `cre_cycle`.
//
// Bank CRE delinquency (all / 100 largest / other banks) with a 1–4 quarter
// forecast, the Fed CRE price index and the net share of banks tightening CRE
// standards (SLOOS), which leads both prices and delinquency.

import { useQuery } from '@tanstack/react-query';
import { yearTicks } from '../../lib/utils';
import {
  Area,
  CartesianGrid,
  ComposedChart,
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

export interface CreHistoryPoint {
  quarter: string; delinquency: number | null; delinq_large: number | null; delinq_other: number | null;
  chargeoff: number | null; price_chg4_pct: number | null; sloos: number | null;
}
export interface CreBlock {
  path: { h: number; point: number; lower: number; upper: number }[];
  latest: Record<string, number>;
  stress_shock: { price_chg4: number; sloos: number };
  history: CreHistoryPoint[] | null;
  units: string;
}

const pct = (v: number | null | undefined, d = 2) => (v == null ? '—' : `${v.toFixed(d)}%`);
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

export default function CommercialRealEstatePanel() {
  const { data, isLoading } = useQuery({
    queryKey: ['macroViews'],
    queryFn: () => getMacroViews().then((r) => r.data),
    staleTime: 15 * 60_000,
  });
  if (isLoading) return <Panel title="Commercial Real Estate"><LoadingCursor /></Panel>;
  const cre = data?.cre;
  const meth = data?.methodology?.cre_cycle;
  if (!cre || !cre.path.length) {
    return (
      <Panel title="Commercial Real Estate">
        <div className="muted" style={{ fontSize: 11 }}>No CRE data in this bundle — run macrobot&apos;s cre_cycle model.</div>
      </Panel>
    );
  }
  const L = cre.latest;
  const end = cre.path.at(-1)!;
  const sloos = L.sloos ?? null;
  const shock = cre.stress_shock;
  const lastQ = cre.history?.at(-1)?.quarter;
  const path = cre.path.map((p) => ({ ...p, label: p.h === 0 ? 'now' : `+${p.h}q`, band: [p.lower, p.upper] }));

  return (
    <Panel title="Commercial Real Estate"
      subtitle={<>Bank CRE loans · {lastQ?.slice(0, 7) ?? ''} · lending standards lead prices and delinquency <DocLink m={meth} /></>}>
      <div className="stack">
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
          <Tile label="Delinquency · all banks" value={pct(L.delinquency)}
            sub={`100 largest ${pct(L.delinquency_large)} · other banks ${pct(L.delinquency_other)} · charge-offs ${pct(L.chargeoff)}`} />
          <Tile label="Forecast in 4 quarters" value={pct(end.point)}
            color={end.point > (L.delinquency ?? 0) + 0.1 ? COLORS.negative : end.point < (L.delinquency ?? 0) - 0.1 ? COLORS.positive : undefined}
            sub={`90% band ${pct(end.lower)} – ${pct(end.upper)}`} />
          <Tile label="CRE prices" value={L.price_chg4_pct == null ? '—' : signed(L.price_chg4_pct, 1, '%')}
            sub={`over the past year · ${L.price_drawdown_pct == null ? '' : `${Math.abs(L.price_drawdown_pct).toFixed(1)}% below the peak`}`} />
          <Tile label="Banks tightening CRE standards" value={sloos == null ? '—' : signed(sloos, 1, '')}
            color={sloos == null ? undefined : sloos > 10 ? COLORS.negative : sloos < 0 ? COLORS.positive : undefined}
            sub={`net % (SLOOS) · ${sloos != null && sloos < 0 ? 'easing' : 'tightening'}${L.loan_growth_pct != null ? ` · CRE loans ${signed(L.loan_growth_pct, 1, '%')} y/y` : ''}`} />
          {L.dq_h4_stress != null && (
            <Tile label={`Stress · prices ${signed(shock.price_chg4, 0, '%')}, SLOOS ${signed(shock.sloos, 0, '')}`}
              value={pct(L.dq_h4_stress)} color={COLORS.negative} sub="delinquency a year out" />
          )}
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: 14 }}>
          <div>
            {head('Delinquency forecast · 90% band')}
            <ResponsiveContainer width="100%" height={200}>
              <ComposedChart data={path} margin={{ top: 6, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
                <XAxis dataKey="label" tick={axisTick} stroke={COLORS.border} />
                <YAxis tick={axisTick} stroke={COLORS.border} width={40} domain={[0, 'auto']} tickFormatter={(v: number) => `${v.toFixed(1)}%`} />
                <Tooltip content={({ active, payload, label }) => {
                  const p = payload?.[0]?.payload as (typeof path)[number] | undefined;
                  return active && p ? (
                    <TooltipShell title={label}>
                      <div>{pct(p.point)} ({pct(p.lower)} – {pct(p.upper)})</div>
                    </TooltipShell>
                  ) : null;
                }} />
                <Area dataKey="band" stroke="none" fill={COLORS.accent} fillOpacity={0.15} isAnimationActive={false} />
                <Line dataKey="point" stroke={COLORS.accent} strokeWidth={1.8} dot isAnimationActive={false} />
                {L.dq_h4_stress != null && <ReferenceLine y={L.dq_h4_stress} stroke={COLORS.negative} strokeDasharray="4 3"
                  label={{ value: 'stress', fill: COLORS.negative, fontSize: 9, position: 'insideTopRight' }} />}
              </ComposedChart>
            </ResponsiveContainer>
          </div>

          {cre.history && (
            <div>
              {head('Delinquency rate by bank size · %')}
              <ResponsiveContainer width="100%" height={200}>
                <LineChart data={cre.history} margin={{ top: 6, right: 12, bottom: 0, left: 0 }}>
                  <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
                  <XAxis dataKey="quarter" tick={axisTick} stroke={COLORS.border} ticks={yearTicks(cre.history.map((r) => r.quarter))} interval={0} tickFormatter={(d: string) => d.slice(0, 4)} />
                  <YAxis tick={axisTick} stroke={COLORS.border} width={32} tickFormatter={(v: number) => `${v}%`} />
                  <Tooltip content={({ active, payload, label }) =>
                    active && payload?.length ? (
                      <TooltipShell title={label}>
                        {payload.map((p) => (
                          <div key={String(p.dataKey)} style={{ color: p.color }}>{p.name}: {pct(Number(p.value))}</div>
                        ))}
                      </TooltipShell>
                    ) : null} />
                  <Line dataKey="delinquency" name="All banks" stroke={COLORS.accent} strokeWidth={1.8} dot={false} isAnimationActive={false} />
                  <Line dataKey="delinq_large" name="100 largest" stroke={COLORS.negative} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
                  <Line dataKey="delinq_other" name="Other banks" stroke={COLORS.chartSecondary} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
              <div className="muted" style={{ fontSize: 9 }}>
                <span style={{ color: COLORS.accent }}>━</span> all banks · <span style={{ color: COLORS.negative }}>╌</span> 100 largest · <span style={{ color: COLORS.chartSecondary }}>╌</span> other banks
              </div>
            </div>
          )}
        </div>

        {cre.history && (
          <div>
            {head('Lending standards lead prices · SLOOS net % tightening vs CRE price change over 4 quarters (%)')}
            <ResponsiveContainer width="100%" height={180}>
              <LineChart data={cre.history} margin={{ top: 6, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
                <XAxis dataKey="quarter" tick={axisTick} stroke={COLORS.border} ticks={yearTicks(cre.history.map((r) => r.quarter))} interval={0} tickFormatter={(d: string) => d.slice(0, 4)} />
                <YAxis tick={axisTick} stroke={COLORS.border} width={32} />
                <ReferenceLine y={0} stroke={COLORS.borderBright} />
                <Tooltip content={({ active, payload, label }) =>
                  active && payload?.length ? (
                    <TooltipShell title={label}>
                      {payload.map((p) => (
                        <div key={String(p.dataKey)} style={{ color: p.color }}>{p.name}: {signed(Number(p.value), 1)}</div>
                      ))}
                    </TooltipShell>
                  ) : null} />
                <Line dataKey="sloos" name="Banks tightening (net %)" stroke={COLORS.negative} dot={false} strokeWidth={1.6} isAnimationActive={false} />
                <Line dataKey="price_chg4_pct" name="CRE prices, 4q %" stroke={COLORS.chartSecondary} dot={false} strokeWidth={1.6} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
            <div className="muted" style={{ fontSize: 9 }}>
              <span style={{ color: COLORS.negative }}>━</span> banks tightening · <span style={{ color: COLORS.chartSecondary }}>━</span> CRE price change. Tightening has preceded price falls by two to four quarters since 1991.
            </div>
          </div>
        )}

        <div className="muted" style={{ fontSize: 10, border: `1px solid ${COLORS.border}`, padding: '6px 10px', background: COLORS.bgPanel, lineHeight: 1.5 }}>
          Bank loans only. CMBS, insurers and debt funds hold much of the stressed office debt, and office is not split out in free public data, which is why the
          2022–24 price fall left bank delinquency far below 2009. The forecast has an edge over no-change for 1–3 quarters; beyond a year it adds little.
        </div>
      </div>
    </Panel>
  );
}
