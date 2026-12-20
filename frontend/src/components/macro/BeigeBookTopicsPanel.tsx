// Fed commentary — macrobot `beige_book_topics`.
//
// Every Beige Book since 2001, split by District and topic and scored with
// FinBERT (no hindsight: trained before 2014). Tiles = latest tone by topic
// against its own history; grid = District × topic for the latest report;
// chart = topic tone over time; quotes = what the Districts actually said,
// with Claude Haiku's live reads (display-only) beside the FinBERT numbers.

import { useState } from 'react';
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { COLORS } from '../../lib/colors';
import type { MacroViews } from '../../lib/types';
import Panel from '../shared/Panel';
import TooltipShell from '../charts/TooltipShell';
import DocLink from './DocLink';

export interface BbtPoint { date: string; tone: number | null; tone_z: number | null; neg_share: number | null; direction: number | null; national: number | null; n_districts?: number | null }
export interface BbtQuote { topic: string; side: 'negative' | 'positive'; district: string; tone: number; sentence: string }
export interface BbtLlmRow { section: string; topic: string; direction: number; confidence: string; quote: string; summary: string }
export interface BeigeBookTopics {
  latest_release: string;
  topics: Record<string, BbtPoint[]>;
  district_latest: ({ district: string } & Record<string, number | string | null>)[] | null;
  district_history: ({ date: string } & Record<string, number | string | null>)[] | null;
  quotes: BbtQuote[] | null;
  llm: { model: string | null; rows: BbtLlmRow[] } | null;
}

const TOPICS: { key: string; label: string; dir?: boolean }[] = [
  { key: 'overall', label: 'Overall' },
  { key: 'labor', label: 'Labor' },
  { key: 'consumer', label: 'Consumer' },
  { key: 'housing', label: 'Housing' },
  { key: 'cre', label: 'CRE' },
  { key: 'credit_quality', label: 'Credit quality' },
  { key: 'lending', label: 'Lending' },
  { key: 'manufacturing', label: 'Manufacturing' },
  { key: 'outlook', label: 'Outlook' },
  { key: 'prices', label: 'Prices', dir: true },
  { key: 'wages', label: 'Wages', dir: true },
];
const DISTRICTS: [string, string][] = [
  ['boston', 'Boston'], ['new_york', 'New York'], ['philadelphia', 'Philadelphia'], ['cleveland', 'Cleveland'],
  ['richmond', 'Richmond'], ['atlanta', 'Atlanta'], ['chicago', 'Chicago'], ['st_louis', 'St. Louis'],
  ['minneapolis', 'Minneapolis'], ['kansas_city', 'Kansas City'], ['dallas', 'Dallas'], ['san_francisco', 'San Francisco'],
];
const DNAME = Object.fromEntries([...DISTRICTS, ['national', 'National Summary']]);
const LINE_COLORS = [COLORS.accent, COLORS.chartSecondary, COLORS.chartTertiary, COLORS.chart6mo, COLORS.negative];
const axisTick = { fill: COLORS.textSecondary, fontSize: 10 };
const head = (t: string) => (
  <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase', marginBottom: 4 }}>{t}</div>
);
const signed = (x: number, dp = 1) => `${x >= 0 ? '+' : ''}${x.toFixed(dp)}`;

// Tone runs about −0.6 … +0.6; colour saturates at ±0.5.
function toneBg(v: number | null | undefined): string {
  if (v == null) return COLORS.bgPanel;
  const s = Math.min(Math.abs(v) / 0.5, 1);
  return `color-mix(in srgb, ${v < 0 ? COLORS.negative : COLORS.positive} ${Math.round(s * 50)}%, ${COLORS.bgPanel})`;
}

function TopicTile({ label: title, pts, dir }: { label: string; pts: BbtPoint[]; dir?: boolean }) {
  const last = pts.at(-1);
  const prev = pts.at(-2);
  if (!last) return null;
  if (dir) {
    // Prices and wages nearly always "rise" in the Beige Book: judge the pace against history.
    const ds = pts.map((p) => p.direction).filter((v): v is number => v != null);
    const mean = ds.reduce((a, b) => a + b, 0) / Math.max(ds.length, 1);
    const sd = Math.sqrt(ds.reduce((a, b) => a + (b - mean) ** 2, 0) / Math.max(ds.length - 1, 1)) || 1;
    const d = last.direction ?? 0;
    const z = (d - mean) / sd;
    const label = d < 0 ? 'Easing' : z > 0.5 ? 'Rising faster' : z < -0.5 ? 'Rising slower' : 'Usual pace';
    return (
      <div style={{ border: `1px solid ${COLORS.border}`, padding: '8px 10px', background: COLORS.bgPanel }}>
        <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase' }}>{title}</div>
        <div style={{ fontSize: 16, fontWeight: 700, color: z > 0.5 ? COLORS.negative : z < -0.5 ? COLORS.positive : COLORS.textPrimary }}>
          {label}
        </div>
        <div className="muted" style={{ fontSize: 10 }}>net {signed(d, 2)} up vs down · usual {signed(mean, 2)}</div>
      </div>
    );
  }
  const z = last.tone_z ?? 0;
  const chg = last.tone != null && prev?.tone != null ? last.tone - prev.tone : null;
  const nd = last.n_districts ?? null;
  const neg = last.neg_share != null && nd != null ? Math.round(last.neg_share * nd) : null;
  return (
    <div style={{ border: `1px solid ${COLORS.border}`, padding: '8px 10px', background: toneBg(z / 4) }}>
      <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase' }}>{title}</div>
      <div style={{ fontSize: 18, fontWeight: 700, color: COLORS.textPrimary }}>
        {signed(z, 1)}<span className="muted" style={{ fontSize: 10, fontWeight: 400 }}> sd</span>
        {chg != null && Math.abs(chg) >= 0.02 && (
          <span style={{ fontSize: 12, marginLeft: 6, color: chg < 0 ? COLORS.negative : COLORS.positive }}>{chg < 0 ? '▼' : '▲'}</span>
        )}
      </div>
      <div className="muted" style={{ fontSize: 10 }}>{neg != null ? `${neg} of ${nd} Districts negative` : ''}</div>
    </div>
  );
}

export default function BeigeBookTopicsPanel({ views }: { views: MacroViews }) {
  const bb = (views as MacroViews & { beige_book_topics?: BeigeBookTopics }).beige_book_topics;
  const meth = views.methodology?.beige_book_topics;
  const [picked, setPicked] = useState<string[]>(['labor', 'consumer', 'credit_quality', 'housing']);
  const [quoteTopic, setQuoteTopic] = useState('credit_quality');
  if (!bb) return null;

  // Chart rows: one per release, a column per picked topic's z-score.
  const dates = (bb.topics.overall ?? []).map((p) => p.date);
  const byTopic = Object.fromEntries(Object.entries(bb.topics).map(([k, v]) => [k, new Map(v.map((p) => [p.date, p]))]));
  const chart = dates.map((d) => ({ date: d, ...Object.fromEntries(picked.map((t) => [t, byTopic[t]?.get(d)?.tone_z ?? null])) }));
  const gridTopics = TOPICS.filter((t) => !t.dir);
  const yearTicks = dates.filter((d, i) => i === 0 || d.slice(0, 4) !== dates[i - 1].slice(0, 4));
  const dl = new Map((bb.district_latest ?? []).map((r) => [r.district, r]));
  const llm = bb.llm?.rows.filter((r) => r.topic === quoteTopic) ?? [];
  const llmRows = [...llm].sort((a, b) => a.direction - b.direction);
  const finbert = (bb.quotes ?? []).filter((q) => q.topic === quoteTopic);
  const llmMean = llm.filter((r) => r.section !== 'national');
  const avg = llmMean.length ? llmMean.reduce((s, r) => s + r.direction, 0) / llmMean.length : null;

  return (
    <Panel title="Fed Commentary · Beige Book"
      subtitle={<>12 District reports by topic · latest {bb.latest_release} · FinBERT tone, Claude Haiku reads <DocLink m={meth} /></>}>
      <div className="stack">
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(116px, 1fr))', gap: 6 }}>
          {TOPICS.map((t) => bb.topics[t.key] && <TopicTile key={t.key} label={t.label} pts={bb.topics[t.key]} dir={t.dir} />)}
        </div>
        <div className="muted" style={{ fontSize: 10 }}>
          Tone vs its own 2001+ history (sd) · ▲▼ change from the previous report · prices and wages show direction, red = rising.
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(420px, 1fr))', gap: 16 }}>
          <div>
            {head(`Latest report by District · tone`)}
            <div style={{ overflowX: 'auto' }}>
              <div style={{ display: 'grid', gridTemplateColumns: `96px repeat(${gridTopics.length}, minmax(34px, 1fr))`, gap: 2, minWidth: 440 }}>
                <span />
                {gridTopics.map((t) => (
                  <div key={t.key} className="muted" style={{ fontSize: 8, textAlign: 'center', alignSelf: 'end', lineHeight: 1.1 }}>{t.label}</div>
                ))}
                {DISTRICTS.map(([k, name]) => (
                  <div key={k} style={{ display: 'contents' }}>
                    <div style={{ fontSize: 10, color: COLORS.textPrimary, padding: '3px 0' }}>{name}</div>
                    {gridTopics.map((t) => {
                      const v = dl.get(k)?.[t.key];
                      const num = typeof v === 'number' ? v : null;
                      return (
                        <div key={t.key} title={`${name} · ${t.label}: ${num == null ? 'not discussed' : signed(num, 2)}`}
                          style={{ background: toneBg(num), border: `1px solid ${COLORS.border}`, minHeight: 18, fontSize: 9, textAlign: 'center',
                            color: COLORS.textPrimary, fontVariantNumeric: 'tabular-nums', lineHeight: '18px' }}>
                          {num == null ? '' : (num * 100).toFixed(0)}
                        </div>
                      );
                    })}
                  </div>
                ))}
              </div>
            </div>
            <div className="muted" style={{ fontSize: 9, marginTop: 4 }}>
              P(positive) − P(negative) × 100, averaged over each District&apos;s sentences on the topic · blank = not discussed
            </div>
          </div>

          <div>
            {head('Topic tone over time · sd from the 2001+ mean')}
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginBottom: 6 }}>
              {gridTopics.map((t) => {
                const on = picked.includes(t.key);
                return (
                  <button key={t.key} type="button"
                    onClick={() => setPicked(on ? picked.filter((p) => p !== t.key) : [...picked, t.key].slice(-5))}
                    style={{ fontSize: 9, padding: '2px 6px', cursor: 'pointer', background: on ? COLORS.borderBright : 'transparent',
                      color: on ? LINE_COLORS[picked.indexOf(t.key)] : COLORS.textSecondary, border: `1px solid ${COLORS.border}` }}>
                    {t.label}
                  </button>
                );
              })}
            </div>
            <ResponsiveContainer width="100%" height={230}>
              <LineChart data={chart} margin={{ top: 4, right: 10, bottom: 0, left: 0 }}>
                <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
                <XAxis dataKey="date" tick={axisTick} stroke={COLORS.border} ticks={yearTicks} tickFormatter={(d: string) => d.slice(0, 4)} interval="preserveStartEnd" minTickGap={20} />
                <YAxis tick={axisTick} stroke={COLORS.border} width={28} />
                <ReferenceLine y={0} stroke={COLORS.borderBright} />
                <Tooltip content={({ active, payload, label }) =>
                  active && payload?.length ? (
                    <TooltipShell title={label}>
                      {payload.map((p) => (
                        <div key={String(p.dataKey)} style={{ color: p.color }}>
                          {TOPICS.find((t) => t.key === p.dataKey)?.label}: {p.value == null ? '—' : signed(Number(p.value), 2)}
                        </div>
                      ))}
                    </TooltipShell>
                  ) : null} />
                {picked.map((t, i) => (
                  <Line key={t} dataKey={t} stroke={LINE_COLORS[i]} dot={false} strokeWidth={1.6} isAnimationActive={false} connectNulls />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap', marginBottom: 6 }}>
            {head('What the Districts said')}
            {gridTopics.concat(TOPICS.filter((t) => t.dir)).map((t) => (
              <button key={t.key} type="button" onClick={() => setQuoteTopic(t.key)}
                style={{ fontSize: 9, padding: '2px 6px', cursor: 'pointer', background: quoteTopic === t.key ? COLORS.borderBright : 'transparent',
                  color: quoteTopic === t.key ? COLORS.accent : COLORS.textSecondary, border: `1px solid ${COLORS.border}` }}>
                {t.label}
              </button>
            ))}
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(380px, 1fr))', gap: 16 }}>
            <div>
              <div className="muted" style={{ fontSize: 10, marginBottom: 4 }}>
                Claude Haiku, per District{avg != null ? ` · average ${signed(avg, 2)} on a −2…+2 scale` : ''}
              </div>
              {llmRows.length === 0 && <div className="muted" style={{ fontSize: 10 }}>No live read for this topic.</div>}
              {llmRows.map((r) => (
                <div key={r.section} style={{ display: 'grid', gridTemplateColumns: '92px 28px 1fr', gap: 6, fontSize: 10, padding: '3px 0', borderBottom: `1px solid ${COLORS.border}` }}>
                  <span style={{ color: COLORS.textPrimary }}>{DNAME[r.section] ?? r.section}</span>
                  <span style={{ fontWeight: 700, color: r.direction < 0 ? COLORS.negative : r.direction > 0 ? COLORS.positive : COLORS.textSecondary }}>
                    {signed(r.direction, 0)}
                  </span>
                  <span style={{ color: COLORS.textSecondary }}>&ldquo;{r.quote}&rdquo;</span>
                </div>
              ))}
            </div>
            <div>
              <div className="muted" style={{ fontSize: 10, marginBottom: 4 }}>FinBERT: most negative and most positive sentences</div>
              {finbert.map((q, i) => (
                <div key={i} style={{ fontSize: 10, padding: '4px 0', borderBottom: `1px solid ${COLORS.border}` }}>
                  <span style={{ color: q.side === 'negative' ? COLORS.negative : COLORS.positive, fontWeight: 700 }}>{signed(q.tone, 2)}</span>
                  <span className="muted"> · {DNAME[q.district] ?? q.district} · </span>
                  <span style={{ color: COLORS.textPrimary }}>{q.sentence}</span>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="muted" style={{ fontSize: 10, border: `1px solid ${COLORS.border}`, padding: '6px 10px', background: COLORS.bgPanel, lineHeight: 1.5 }}>
          FinBERT scores the full history the same way every time and carries no hindsight, so it is the series tested against the data.
          Haiku reads only reports published since November 2026; it is shown for the detail and the quotes, and enters no model until it has
          built a live record. Districts are weighted equally (Cleveland Fed research finds the District average forecasts recessions better
          than the National Summary).
        </div>
      </div>
    </Panel>
  );
}
