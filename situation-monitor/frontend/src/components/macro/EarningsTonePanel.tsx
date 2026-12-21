// Earnings releases — macrobot `earnings_tone`.
//
// Quarterly earnings press releases (8-K Item 2.02) for ~90 companies in
// credit-relevant groups, scored with FinBERT by topic. Grid = latest quarter's
// tone (vs each group's own history) by group × topic, with guidance and credit
// talk; chart = one group's topics over time; quotes and per-firm guidance.

import { useState } from 'react';
import { Bar, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { COLORS } from '../../lib/colors';
import type { MacroViews } from '../../lib/types';
import Panel from '../shared/Panel';
import TooltipShell from '../charts/TooltipShell';
import DocLink from './DocLink';

interface TopicPoint { quarter: string; tone: number | null; z: number | null; n_firms: number; complete: number }
interface GroupQ { quarter: string; guidance_net: number | null; credit_per_k: number | null; uncertainty_per_k: number | null }
export interface EarningsTone {
  latest_quarter: string;
  groups: Record<string, { topics: Record<string, TopicPoint[]>; quarterly: GroupQ[]; tickers: string[] }>;
  quotes: { group: string; topic: string; side: string; ticker: string; tone: number; sentence: string }[] | null;
  latest_firms: { ticker: string; group: string; filed: string; guidance: number | null; credit_per_k: number; uncertainty_per_k: number }[] | null;
}

const GROUPS: [string, string][] = [
  ['bdc', 'BDCs'], ['banks', 'Banks'], ['consumer_lenders', 'Card & consumer lenders'], ['retail', 'Retail & restaurants'],
  ['homebuilders', 'Homebuilders'], ['transports_industrials', 'Transports & industrials'], ['staffing', 'Staffing'],
];
const TOPICS: [string, string][] = [
  ['results', 'Results'], ['demand', 'Demand'], ['costs', 'Costs'], ['guidance', 'Guidance'], ['outlook', 'Outlook'],
  ['credit_quality', 'Credit'], ['liquidity', 'Liquidity'],
];
const LINE_COLORS = [COLORS.accent, COLORS.chartSecondary, COLORS.chartTertiary, COLORS.negative];
const axisTick = { fill: COLORS.textSecondary, fontSize: 10 };
const head = (t: string) => (
  <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase', marginBottom: 4 }}>{t}</div>
);
const signed = (x: number, dp = 1) => `${x >= 0 ? '+' : ''}${x.toFixed(dp)}`;
const zBg = (z: number | null | undefined) => {
  if (z == null) return COLORS.bgPanel;
  const s = Math.min(Math.abs(z) / 2, 1);
  return `color-mix(in srgb, ${z < 0 ? COLORS.negative : COLORS.positive} ${Math.round(s * 50)}%, ${COLORS.bgPanel})`;
};

export default function EarningsTonePanel({ views }: { views: MacroViews }) {
  const et = (views as MacroViews & { earnings_tone?: EarningsTone }).earnings_tone;
  const meth = views.methodology?.earnings_tone;
  const [group, setGroup] = useState('banks');
  if (!et) return null;

  // Latest complete quarter per group/topic for the grid.
  const latest = (g: string, t: string) => {
    const pts = (et.groups[g]?.topics[t] ?? []).filter((p) => p.complete === 1);
    return pts.at(-1);
  };
  const lastQ = (g: string) => (et.groups[g]?.quarterly ?? []).at(-1);
  const gq = et.groups[group];
  const lines = ['results', 'demand', 'outlook', 'credit_quality'].filter((t) => gq?.topics[t]);
  const quarters = gq ? [...new Set(Object.values(gq.topics).flatMap((v) => v.map((p) => p.quarter)))].sort() : [];
  const guide = new Map((gq?.quarterly ?? []).map((q) => [q.quarter, q.guidance_net]));
  const chart = quarters.map((q) => ({
    quarter: q,
    guidance: guide.get(q) ?? null,
    ...Object.fromEntries(lines.map((t) => [t, gq?.topics[t]?.find((p) => p.quarter === q)?.z ?? null])),
  }));
  const quotes = (et.quotes ?? []).filter((q) => q.group === group);
  const firms = (et.latest_firms ?? []).filter((f) => f.group === group).sort((a, b) => (a.guidance ?? 0) - (b.guidance ?? 0));

  return (
    <Panel title="Earnings Releases"
      subtitle={<>Management&apos;s own words, ~90 companies by credit-relevant group · FinBERT tone · latest {et.latest_quarter} <DocLink m={meth} /></>}>
      <div className="stack">
        <div>
          {head('Latest complete quarter · tone vs each group’s own history (sd)')}
          <div style={{ overflowX: 'auto' }}>
            <div style={{ display: 'grid', gridTemplateColumns: `170px repeat(${TOPICS.length}, minmax(56px, 1fr)) 84px 84px`, gap: 2, minWidth: 900 }}>
              <span />
              {TOPICS.map(([, l]) => <div key={l} className="muted" style={{ fontSize: 9, textAlign: 'center' }}>{l}</div>)}
              <div className="muted" style={{ fontSize: 9, textAlign: 'center' }}>Guidance net</div>
              <div className="muted" style={{ fontSize: 9, textAlign: 'center' }}>Credit talk /1k</div>
              {GROUPS.filter(([g]) => et.groups[g]).map(([g, label]) => {
                const q = lastQ(g);
                return (
                  <div key={g} style={{ display: 'contents' }}>
                    <button type="button" onClick={() => setGroup(g)}
                      style={{ textAlign: 'left', fontSize: 10, padding: '4px 6px', cursor: 'pointer', border: `1px solid ${COLORS.border}`,
                        background: g === group ? COLORS.borderBright : 'transparent', color: g === group ? COLORS.accent : COLORS.textPrimary }}>
                      {label}
                    </button>
                    {TOPICS.map(([t]) => {
                      const p = latest(g, t);
                      return (
                        <div key={t} title={p ? `${label} · ${t}: tone ${signed(p.tone ?? 0, 2)}, ${signed(p.z ?? 0)} sd, ${p.n_firms} firms (${p.quarter})` : 'too few firms'}
                          style={{ background: zBg(p?.z), border: `1px solid ${COLORS.border}`, fontSize: 10, textAlign: 'center', lineHeight: '24px', color: COLORS.textPrimary }}>
                          {p?.z == null ? '' : signed(p.z)}
                        </div>
                      );
                    })}
                    <div style={{ border: `1px solid ${COLORS.border}`, fontSize: 10, textAlign: 'center', lineHeight: '24px',
                      color: q?.guidance_net == null ? COLORS.textSecondary : q.guidance_net < 0 ? COLORS.negative : q.guidance_net > 0 ? COLORS.positive : COLORS.textPrimary }}>
                      {q?.guidance_net == null ? '—' : signed(q.guidance_net * 100, 0) + '%'}
                    </div>
                    <div style={{ border: `1px solid ${COLORS.border}`, fontSize: 10, textAlign: 'center', lineHeight: '24px', color: COLORS.textPrimary }}>
                      {q?.credit_per_k == null ? '—' : q.credit_per_k.toFixed(1)}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
          <div className="muted" style={{ fontSize: 9, marginTop: 4 }}>
            Click a group for its history · guidance net = share of firms raising minus share cutting (latest quarter, may be in progress) · blank = fewer than 3 firms
          </div>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(420px, 1fr))', gap: 16 }}>
          <div>
            {head(`${GROUPS.find(([g]) => g === group)?.[1] ?? group} · topic tone (sd) and guidance net over time`)}
            <ResponsiveContainer width="100%" height={230}>
              <ComposedChart data={chart} margin={{ top: 4, right: 10, bottom: 0, left: 0 }}>
                <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
                <XAxis dataKey="quarter" tick={axisTick} stroke={COLORS.border} interval={7} />
                <YAxis yAxisId="z" tick={axisTick} stroke={COLORS.border} width={28} />
                <YAxis yAxisId="g" orientation="right" tick={axisTick} stroke={COLORS.border} width={34} domain={[-1, 1]} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} />
                <ReferenceLine yAxisId="z" y={0} stroke={COLORS.borderBright} />
                <Tooltip content={({ active, payload, label }) =>
                  active && payload?.length ? (
                    <TooltipShell title={label}>
                      {payload.filter((p) => p.value != null).map((p) => (
                        <div key={String(p.dataKey)} style={{ color: p.color }}>
                          {p.dataKey === 'guidance' ? `Guidance net ${Math.round(Number(p.value) * 100)}%` : `${TOPICS.find(([t]) => t === p.dataKey)?.[1]}: ${signed(Number(p.value), 2)} sd`}
                        </div>
                      ))}
                    </TooltipShell>
                  ) : null} />
                <Bar yAxisId="g" dataKey="guidance" fill={COLORS.textDim} isAnimationActive={false} />
                {lines.map((t, i) => (
                  <Line key={t} yAxisId="z" dataKey={t} stroke={LINE_COLORS[i]} dot={false} strokeWidth={1.5} connectNulls isAnimationActive={false} />
                ))}
              </ComposedChart>
            </ResponsiveContainer>
            <div className="muted" style={{ fontSize: 9 }}>
              {lines.map((t, i) => <span key={t} style={{ marginRight: 10 }}><span style={{ color: LINE_COLORS[i] }}>━</span> {TOPICS.find(([k]) => k === t)?.[1]}</span>)}
              <span style={{ color: COLORS.textDim }}>▮</span> guidance net (right axis)
            </div>
          </div>
          <div>
            {head('What management said · latest quarter')}
            {quotes.slice(0, 8).map((q, i) => (
              <div key={i} style={{ fontSize: 10, padding: '4px 0', borderBottom: `1px solid ${COLORS.border}` }}>
                <span style={{ color: q.side === 'negative' ? COLORS.negative : COLORS.positive, fontWeight: 700 }}>{signed(q.tone, 2)}</span>
                <span className="muted"> · {q.ticker} · {q.topic.replace('_', ' ')} · </span>
                <span style={{ color: COLORS.textPrimary }}>{q.sentence}</span>
              </div>
            ))}
            {firms.length > 0 && (
              <div style={{ marginTop: 8, display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {firms.map((f) => (
                  <span key={f.ticker} title={`filed ${f.filed} · credit talk ${f.credit_per_k.toFixed(1)}/1k`}
                    style={{ fontSize: 10, padding: '2px 6px', border: `1px solid ${COLORS.border}`,
                      color: f.guidance == null ? COLORS.textSecondary : f.guidance < 0 ? COLORS.negative : f.guidance > 0 ? COLORS.positive : COLORS.textPrimary }}>
                    {f.ticker} {f.guidance == null ? '·' : f.guidance > 0 ? '▲' : f.guidance < 0 ? '▼' : '='}
                  </span>
                ))}
                <span className="muted" style={{ fontSize: 9, alignSelf: 'center' }}>guidance this quarter: ▲ raised · = kept · ▼ cut · · none given</span>
              </div>
            )}
          </div>
        </div>
      </div>
    </Panel>
  );
}
