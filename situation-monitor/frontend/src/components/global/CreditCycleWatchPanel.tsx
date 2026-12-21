// Credit Cycle Watch — macrobot's international credit-cycle models (47 economies).
//
// Reads `cycle_triggers` from the macrobot views bundle: the world credit view
// (phase, watch level and flags per country from global_credit_cycle, the panel
// local projections, global vs local factors and the crisis logit) joined with
// synthesis/cycle_triggers (pre-downturn markers, nearest phase change, odds,
// and the single-indicator moves that would trigger it, in native units).
// Separate from the TCRED global_macro heatmaps above, which use their own feed.

import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  CartesianGrid, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis,
} from 'recharts';
import { getMacroViews } from '../../lib/api';
import { COLORS } from '../../lib/colors';
import Panel from '../shared/Panel';
import LoadingCursor from '../shared/LoadingCursor';
import TooltipShell from '../charts/TooltipShell';
import DocLink from '../macro/DocLink';
import RangeToggle from '../shared/RangeToggle';

type Num = number | null;
interface WorldCountry {
  country: string; name: string; corp_phase: string | null; hh_phase: string | null; watch: string; watch_score: number;
  flags: string | null; note: string | null; lp_unemp_12q: Num; lp_npl_12q: Num; crisis_rel_base: Num;
}
interface SummaryRow {
  country: string; cycle: string; phase: string; S: Num; B: Num; thin: boolean; nearest_risk: string | null;
  risk_gap: Num; risk_odds_4q: Num; top_triggers: string | null; markers: Num; marker_list: string | null;
}
interface TriggerRow {
  country: string; cycle: string; phase: string; to: string; score: string; gap: Num; odds_4q: Num;
  indicator: string; unit: string; now: number; needed: number; change: number; move_sd: Num;
}
interface LeadRow { cycle: string; label: string; group: string; events: number; profile: string }
interface TransitionRow { cycle: string; phase: string; future: string; p: number; n: number }
export interface CycleTriggers {
  world: Record<string, unknown> | null;
  countries: WorldCountry[] | null;
  summary: SummaryRow[] | null;
  triggers: TriggerRow[] | null;
  transitions: TransitionRow[] | null;
  leads: LeadRow[] | null;
  markers_legend: Record<string, string>;
  /** `${country}|${cycle}` → quarterly [quarter, build-up B, stress S, phase], since 2000 */
  history?: Record<string, [string, number, number, string][]> | null;
}

const PHASE_COLOR: Record<string, string> = {
  recovery: COLORS.chartSecondary, expansion: COLORS.positive, 'late-cycle': COLORS.accent,
  downturn: COLORS.negative, repair: COLORS.chart6mo, unknown: COLORS.textDim,
};
const WATCH_COLOR: Record<string, string> = { elevated: COLORS.negative, watch: COLORS.accent, calm: COLORS.textSecondary };
const MARKER_SHORT: Record<string, string> = {
  buildup_peaked: 'build-up fading', house_prices_rolling: 'house prices rolling over', debt_service_rising: 'debt service rising',
  stress_turning: 'stress turning up', standards_tightening: 'banks tightening',
};
const LEAD_PICK: Record<string, string[]> = {
  household: ['credit / GDP', 'real house prices % y/y', 'debt service ratio', 'unemployment rate', 'NPL ratio', 'banks tightening standards (net %)'],
  corporate: ['credit / GDP', 'credit-to-GDP gap', 'debt service ratio', 'bankruptcies', 'NPL ratio', 'banks tightening standards (net %)'],
};
const LINE_COLORS = [COLORS.accent, COLORS.chartSecondary, COLORS.chartTertiary, COLORS.negative, COLORS.chart6mo, COLORS.textPrimary];
const axisTick = { fill: COLORS.textSecondary, fontSize: 10 };
const head = (t: string) => (
  <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase', marginBottom: 4 }}>{t}</div>
);
const pct = (v: Num) => (v == null ? '—' : `${Math.round(v * 100)}%`);
const signed = (v: Num, d = 2) => (v == null ? '—' : `${v >= 0 ? '+' : ''}${v.toFixed(d)}`);

function Phase({ p }: { p: string | null }) {
  if (!p) return <span className="muted">—</span>;
  return <span style={{ fontSize: 10, padding: '1px 6px', border: `1px solid ${PHASE_COLOR[p] ?? COLORS.border}`, color: PHASE_COLOR[p] ?? COLORS.textPrimary, whiteSpace: 'nowrap' }}>{p}</span>;
}

// Phase lines of global_credit_cycle.phase (GlobalCreditCycleConfig s_hi, b_late).
const S_HI = 0.5;
const B_LATE = 0.75;
const PATH_OPTIONS = ['3Y', '5Y', '10Y', 'ALL'] as const;
type PathRange = (typeof PATH_OPTIONS)[number];
const PATH_QUARTERS: Record<PathRange, number> = { '3Y': 12, '5Y': 20, '10Y': 40, ALL: Infinity };
interface PathPoint { q: string; x: number; y: number; phase: string; age: number; label: boolean; last: boolean }

function pathFor(rows: [string, number, number, string][] | undefined, range: PathRange): PathPoint[] {
  if (!rows?.length) return [];
  const kept = rows.slice(-Math.min(rows.length, PATH_QUARTERS[range] + 1));
  const stride = range === 'ALL' ? 5 : range === '10Y' ? 2 : 1;
  return kept.map(([q, b, s, ph], i) => {
    const yr = Number(q.slice(0, 4));
    const yearStart = i === 0 || q.slice(0, 4) !== kept[i - 1][0].slice(0, 4);
    return { q, x: b, y: s, phase: ph, age: kept.length > 1 ? i / (kept.length - 1) : 1,
      label: yearStart && (i === 0 || yr % stride === 0), last: i === kept.length - 1 };
  });
}

function PathDot(props: { cx?: number; cy?: number; payload?: PathPoint }) {
  const { cx, cy, payload: p } = props;
  if (cx == null || cy == null || !p) return null;
  const c = PHASE_COLOR[p.phase] ?? COLORS.textDim;
  return (
    <g>
      <circle cx={cx} cy={cy} r={p.last ? 5 : 2.5} fill={c} fillOpacity={0.2 + 0.8 * p.age}
        stroke={p.last ? COLORS.textPrimary : 'none'} strokeWidth={1.25} />
      {(p.label || p.last) && (
        <text x={cx + 6} y={cy - 5} fontSize={9} fill={p.last ? COLORS.textPrimary : COLORS.textSecondary} fontFamily="monospace">
          {p.last ? p.q : p.q.slice(0, 4)}
        </text>
      )}
    </g>
  );
}

function CyclePath({ title, points }: { title: string; points: PathPoint[] }) {
  if (points.length < 2) {
    return <div style={{ minWidth: 0 }}>{head(title)}<div className="muted" style={{ fontSize: 10 }}>No score history.</div></div>;
  }
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  const lo = (v: number) => Math.floor(v * 2) / 2;
  const hi = (v: number) => Math.ceil(v * 2) / 2;
  const x0 = lo(Math.min(-0.5, ...xs)), x1 = hi(Math.max(B_LATE + 0.25, ...xs));
  const y0 = lo(Math.min(-1, ...ys)), y1 = hi(Math.max(S_HI + 0.5, ...ys));
  const zone = (label: string, color: string, xa: number, xb: number, ya: number, yb: number, pos: 'insideTopLeft' | 'insideBottomLeft') => (
    <ReferenceArea x1={xa} x2={xb} y1={ya} y2={yb} fill={color} fillOpacity={0.06} stroke="none" ifOverflow="hidden"
      label={{ value: label, position: pos, fontSize: 9, fill: color, fontFamily: 'monospace' }} />
  );
  const now = points[points.length - 1];
  const ticks = (a: number, b: number) => {
    const step = b - a > 3 ? 1 : 0.5;
    return Array.from({ length: Math.round((b - a) / step) + 1 }, (_, i) => a + i * step);
  };
  return (
    <div style={{ minWidth: 0 }}>
      {head(`${title} · now ${now.phase}`)}
      <ResponsiveContainer width="100%" height={240}>
        <ScatterChart margin={{ top: 8, right: 16, bottom: 14, left: 0 }}>
          <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
          {zone('DOWNTURN / REPAIR · stress high: losses rising or being worked off', PHASE_COLOR.downturn, x0, x1, S_HI, y1, 'insideTopLeft')}
          {zone('RECOVERY · credit below normal, little stress', PHASE_COLOR.recovery, x0, 0, y0, S_HI, 'insideBottomLeft')}
          {zone('EXPANSION', PHASE_COLOR.expansion, 0, B_LATE, y0, S_HI, 'insideBottomLeft')}
          {zone('LATE CYCLE', PHASE_COLOR['late-cycle'], B_LATE, x1, y0, S_HI, 'insideBottomLeft')}
          <XAxis type="number" dataKey="x" domain={[x0, x1]} ticks={ticks(x0, x1)} tick={axisTick} stroke={COLORS.border} tickFormatter={(v: number) => v.toFixed(1)}
            label={{ value: 'build-up (B)', position: 'insideBottom', offset: -8, fontSize: 9, fill: COLORS.textSecondary }} />
          <YAxis type="number" dataKey="y" domain={[y0, y1]} ticks={ticks(y0, y1)} tick={axisTick} stroke={COLORS.border} width={48} tickFormatter={(v: number) => v.toFixed(1)}
            label={{ value: 'stress (S)', angle: -90, position: 'insideLeft', offset: 4, fontSize: 9, fill: COLORS.textSecondary }} />
          <ReferenceLine y={S_HI} stroke={PHASE_COLOR.downturn} strokeDasharray="3 3" strokeOpacity={0.6} />
          <ReferenceLine x={0} stroke={COLORS.borderBright} strokeDasharray="3 3" />
          <ReferenceLine x={B_LATE} stroke={PHASE_COLOR['late-cycle']} strokeDasharray="3 3" strokeOpacity={0.6} />
          <Tooltip cursor={false} content={({ active, payload }) => {
            const p = active ? (payload?.[0]?.payload as PathPoint | undefined) : undefined;
            return p ? (
              <TooltipShell title={p.q}>
                <div>build-up {signed(p.x)} · stress {signed(p.y)}</div>
                <div style={{ color: PHASE_COLOR[p.phase] ?? COLORS.textPrimary }}>{p.phase}</div>
              </TooltipShell>
            ) : null;
          }} />
          <Scatter data={points} line={{ stroke: COLORS.textSecondary, strokeOpacity: 0.45, strokeWidth: 1.1 }}
            shape={(props: unknown) => <PathDot {...(props as object)} />} isAnimationActive={false} />
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  );
}

const WATCH_HEAD_PX = 26;
const WATCH_ROW_PX = 23;
const WATCH_VISIBLE_ROWS = 20;

export default function CreditCycleWatchPanel() {
  const { data, isLoading } = useQuery({ queryKey: ['macroViews'], queryFn: () => getMacroViews().then((r) => r.data), staleTime: 15 * 60_000 });
  const [sel, setSel] = useState<string | null>(null);
  const [leadCycle, setLeadCycle] = useState<'household' | 'corporate'>('household');
  const [pathRange, setPathRange] = useState<PathRange>('10Y');
  const ct = (data as (typeof data & { cycle_triggers?: CycleTriggers }) | undefined)?.cycle_triggers;
  const meth = data?.methodology?.cycle_triggers;

  const rows = useMemo(() => {
    if (!ct?.countries) return [];
    const sum = new Map((ct.summary ?? []).map((s) => [`${s.country}|${s.cycle}`, s]));
    return ct.countries.map((c) => {
      const corp = sum.get(`${c.country}|corporate`);
      const hh = sum.get(`${c.country}|household`);
      const cands = [corp, hh].filter((x): x is SummaryRow => !!x && !x.thin && x.risk_odds_4q != null);
      const risk = cands.sort((a, b) => (b.risk_odds_4q ?? 0) - (a.risk_odds_4q ?? 0))[0];
      const markers = new Set([...(corp?.marker_list ?? '').split(', '), ...(hh?.marker_list ?? '').split(', ')].filter(Boolean));
      return { ...c, corp, hh, risk, markers };
    }).sort((a, b) => b.watch_score - a.watch_score || b.markers.size - a.markers.size || (b.risk?.risk_odds_4q ?? 0) - (a.risk?.risk_odds_4q ?? 0));
  }, [ct]);

  if (isLoading) return <Panel title="Credit Cycle Watch"><LoadingCursor /></Panel>;
  if (!ct?.countries) return null;
  const pick = rows.find((r) => r.country === sel) ?? rows[0];
  const trig = (ct.triggers ?? []).filter((t) => t.country === pick?.country);
  const world = (ct.world ?? {}) as Record<string, unknown>;
  const leads = (ct.leads ?? []).filter((l) => l.cycle === leadCycle && LEAD_PICK[leadCycle].includes(l.label) && l.events >= 15);
  const seen = new Set<string>();
  const leadLines = leads.filter((l) => (seen.has(l.label) ? false : (seen.add(l.label), true)));
  const leadData = Array.from({ length: 13 }, (_, i) => {
    const k = i - 12;
    const row: Record<string, number | string | null> = { k: k === 0 ? 'onset' : `${k}q` };
    for (const l of leadLines) {
      const m = Object.fromEntries(l.profile.split(';').map((x) => x.split(':').map(Number)));
      row[l.label] = m[k] ?? null;
    }
    return row;
  });
  const transFrom = (cycle: string, phase: string | null | undefined) =>
    (ct.transitions ?? []).filter((t) => t.cycle === cycle && t.phase === phase).sort((a, b) => b.p - a.p);
  const phases = world['phases'] as Record<string, Record<string, number>> | undefined;
  const watch = world['watch_levels'] as Record<string, number> | undefined;

  return (
    <Panel title="Credit Cycle Watch"
      subtitle={<>macrobot · {rows.length} economies · phase, watch level, pre-downturn markers and what would trigger the next phase <DocLink m={meth} /></>}>
      <div className="stack">
        <div className="muted" style={{ fontSize: 10, lineHeight: 1.5 }}>
          {watch && <>Watch: {Object.entries(watch).map(([k, v]) => `${v} ${k}`).join(' · ')}. </>}
          {phases?.household && <>Household phases: {Object.entries(phases.household).map(([k, v]) => `${v} ${k}`).join(', ')}. </>}
          {phases?.corporate && <>Corporate: {Object.entries(phases.corporate).map(([k, v]) => `${v} ${k}`).join(', ')}.</>}
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1.5fr) minmax(0, 1fr)', gap: 16 }}>
          <div>
          {/* Fixed row and header heights, and a box that holds a whole number of rows, so the last
              visible row is never cut in half. */}
          <div style={{ overflowX: 'auto', maxHeight: WATCH_HEAD_PX + WATCH_ROW_PX * WATCH_VISIBLE_ROWS + 2, overflowY: 'auto', border: `1px solid ${COLORS.border}` }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 10, minWidth: 620 }}>
              <thead style={{ position: 'sticky', top: 0, background: COLORS.bgPanel }}>
                <tr className="muted" style={{ textAlign: 'left', height: WATCH_HEAD_PX }}>
                  {['Country', 'Corporate', 'Household', 'Watch', 'Markers', 'Nearest risk', 'Odds 4q'].map((h) => (
                    <th key={h} style={{ padding: '5px 6px', fontWeight: 400, fontSize: 9, letterSpacing: '0.08em', textTransform: 'uppercase', borderBottom: `1px solid ${COLORS.border}` }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.country} onClick={() => setSel(r.country)} style={{ height: WATCH_ROW_PX, cursor: 'pointer', background: r.country === pick?.country ? COLORS.borderBright : undefined }}>
                    <td style={{ padding: '4px 6px', color: COLORS.textPrimary, whiteSpace: 'nowrap' }}>{r.name}</td>
                    <td style={{ padding: '4px 6px' }}><Phase p={r.corp_phase} /></td>
                    <td style={{ padding: '4px 6px' }}><Phase p={r.hh_phase} /></td>
                    <td style={{ padding: '4px 6px', color: WATCH_COLOR[r.watch] ?? COLORS.textPrimary }}>{r.watch}</td>
                    <td style={{ padding: '4px 6px' }} title={[...r.markers].map((m) => MARKER_SHORT[m] ?? m).join(', ')}>
                      {Object.keys(MARKER_SHORT).map((m) => (
                        <span key={m} style={{ display: 'inline-block', width: 7, height: 7, marginRight: 2, borderRadius: 4,
                          background: r.markers.has(m) ? COLORS.accent : 'transparent', border: `1px solid ${r.markers.has(m) ? COLORS.accent : COLORS.border}` }} />
                      ))}
                    </td>
                    <td style={{ padding: '4px 6px', color: COLORS.textPrimary, whiteSpace: 'nowrap' }}>{r.risk ? `${r.risk.cycle.slice(0, 4)} → ${r.risk.nearest_risk}` : '—'}</td>
                    <td style={{ padding: '4px 6px', fontVariantNumeric: 'tabular-nums' }}>{pct(r.risk?.risk_odds_4q ?? null)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {rows.length > WATCH_VISIBLE_ROWS && (
            <div className="muted" style={{ fontSize: 9, marginTop: 3 }}>
              {rows.length} economies · scroll the table for the other {rows.length - WATCH_VISIBLE_ROWS}
            </div>
          )}
          </div>

          {pick && (
            <div style={{ minWidth: 0 }}>
              {head(`${pick.name} · what would change the cycle`)}
              <div style={{ fontSize: 10, color: COLORS.textSecondary, marginBottom: 6, lineHeight: 1.45 }}>{pick.note}</div>
              {(['corporate', 'household'] as const).map((cyc) => {
                const s = cyc === 'corporate' ? pick.corp : pick.hh;
                if (!s) return null;
                const tr = trig.filter((t) => t.cycle === cyc);
                const byTo = [...new Set(tr.map((t) => t.to))];
                const tm = transFrom(cyc, s.phase).slice(0, 3);
                return (
                  <div key={cyc} style={{ borderTop: `1px solid ${COLORS.border}`, padding: '6px 0' }}>
                    <div style={{ fontSize: 11, color: COLORS.textPrimary }}>
                      {cyc} <Phase p={s.phase} /> <span className="muted" style={{ fontSize: 10 }}>stress {signed(s.S)} · build-up {signed(s.B)}{s.thin ? ' · thin data' : ''}</span>
                    </div>
                    {s.marker_list && <div style={{ fontSize: 10, color: COLORS.accent, marginTop: 2 }}>markers: {s.marker_list.split(', ').map((m) => MARKER_SHORT[m] ?? m).join(' · ')}</div>}
                    {tm.length > 0 && <div className="muted" style={{ fontSize: 9, marginTop: 2 }}>history: from {s.phase}, a year later {tm.map((t) => `${pct(t.p)} ${t.future}`).join(', ')}</div>}
                    {byTo.map((to) => {
                      const g = tr.filter((t) => t.to === to);
                      return (
                        <div key={to} style={{ marginTop: 4, fontSize: 10 }}>
                          <span style={{ color: PHASE_COLOR[to] ?? COLORS.textPrimary }}>→ {to}</span>
                          <span className="muted"> · gap {signed(g[0].gap)} · odds {pct(g[0].odds_4q)}</span>
                          {g.slice(0, 3).map((t, i) => (
                            <div key={i} style={{ paddingLeft: 10, color: COLORS.textPrimary }}>
                              {t.indicator}: {signed(t.now)} → {signed(t.needed)} <span className="muted">({signed(t.change)} {t.unit}{t.move_sd != null ? `; ${t.move_sd.toFixed(1)} sd` : ''})</span>
                            </div>
                          ))}
                        </div>
                      );
                    })}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {pick && ct.history && (
          <div>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' }}>
              {head(`${pick.name} · path through the cycle · stress vs build-up, quarterly`)}
              <RangeToggle options={PATH_OPTIONS} value={pathRange} onChange={setPathRange} />
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 16 }}>
              {(['corporate', 'household'] as const).map((cyc) => (
                <CyclePath key={cyc} title={cyc} points={pathFor(ct.history?.[`${pick.country}|${cyc}`], pathRange)} />
              ))}
            </div>
            {/* Plain-English key for the four zones (the narrow right-hand zones only fit a short title). */}
            <div className="mono" style={{ display: 'flex', flexWrap: 'wrap', gap: '2px 16px', fontSize: 10, margin: '2px 0 4px' }}>
              {([
                ['downturn', 'DOWNTURN / REPAIR', 'stress is high: losses rising, or being worked off'],
                ['recovery', 'RECOVERY', 'credit below its normal level, little stress: room to grow'],
                ['expansion', 'EXPANSION', 'credit building at a healthy pace'],
                ['late-cycle', 'LATE CYCLE', 'credit stretched well above normal: where downturns start'],
              ] as const).map(([k, t, d]) => (
                <span key={k}><span style={{ color: PHASE_COLOR[k] }}>■ {t}</span> <span className="muted">{d}</span></span>
              ))}
            </div>
            <div className="muted" style={{ fontSize: 9, lineHeight: 1.5 }}>
              Each dot is a quarter, coloured by the phase called then, faded oldest to newest; the outlined dot is now. Stress at or above {S_HI} is
              downturn (stress rising) or repair (falling); below it, build-up sets recovery (&lt;0), expansion or late-cycle (≥{B_LATE}).
              Click a country in the table to switch. Scores use full-history z-scores, so past positions are in-sample.
            </div>
          </div>
        )}

        <div>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
            {head('What came before past downturns · mean z-score, 1990-2026, all countries')}
            {(['household', 'corporate'] as const).map((c) => (
              <button key={c} type="button" onClick={() => setLeadCycle(c)}
                style={{ fontSize: 9, padding: '2px 6px', cursor: 'pointer', border: `1px solid ${COLORS.border}`,
                  background: leadCycle === c ? COLORS.borderBright : 'transparent', color: leadCycle === c ? COLORS.accent : COLORS.textSecondary }}>{c}</button>
            ))}
          </div>
          {/* One small chart per indicator on its own scale: on a shared axis the onset spike in one series
              flattens the 2-3 year lead patterns of the others. */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(230px, 1fr))', gap: 10 }}>
            {leadLines.map((l, i) => (
              <div key={l.label} style={{ border: `1px solid ${COLORS.border}`, padding: '4px 6px 0' }}>
                <div className="mono" style={{ fontSize: 9, color: LINE_COLORS[i % LINE_COLORS.length] }}>{l.label}</div>
                <ResponsiveContainer width="100%" height={92}>
                  <LineChart data={leadData} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                    <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" vertical={false} />
                    <XAxis dataKey="k" tick={axisTick} stroke={COLORS.border} interval={3} />
                    <YAxis tick={axisTick} stroke={COLORS.border} width={30} tickCount={3} domain={['auto', 'auto']}
                      tickFormatter={(v: number) => v.toFixed(1)} />
                    <ReferenceLine y={0} stroke={COLORS.borderBright} />
                    <Tooltip content={({ active, payload, label }) => active && payload?.length ? (
                      <TooltipShell title={String(label)}>
                        <div style={{ color: LINE_COLORS[i % LINE_COLORS.length] }}>{l.label}: {signed(Number(payload[0].value))}</div>
                      </TooltipShell>
                    ) : null} />
                    <Line dataKey={l.label} stroke={LINE_COLORS[i % LINE_COLORS.length]} dot={false} strokeWidth={1.5}
                      isAnimationActive={false} connectNulls />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            ))}
          </div>
          <div className="muted" style={{ fontSize: 9, lineHeight: 1.5 }}>
            Mean z-score by quarter before the onset of past downturns (x axis: quarters before onset).
            <br />Credit growth and house prices peak 2-3 years ahead and fade; house prices turn negative about 3 quarters ahead; debt service climbs through the final year; NPLs, unemployment and bankruptcies are calmest 4-6 quarters ahead, then turn up; banks tighten at the onset.
          </div>
        </div>

        <div className="muted" style={{ fontSize: 10, border: `1px solid ${COLORS.border}`, padding: '6px 10px', background: COLORS.bgPanel, lineHeight: 1.5 }}>
          Triggers are the change in one indicator, holding the others fixed, that would move the stress or build-up score across the phase line;
          odds are how often a move that large happened within a year across all countries. Everything is in-sample (full-history z-scores):
          read it as a ranked watch list, not a probability forecast. Generated doc: macrobot docs/cycle_triggers.md.
        </div>
      </div>
    </Panel>
  );
}
