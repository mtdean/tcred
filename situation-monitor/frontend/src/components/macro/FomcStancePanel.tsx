// FOMC stance — macrobot `fomc_stance`.
//
// How hawkish the Fed's own words are: every statement, set of minutes and
// press conference (Chair only) since 2000, scored sentence by sentence with a
// fixed hawk/dove word list. Tiles = latest reading per document type against
// its history; chart = stance over time; quotes = the sentences behind it and
// Claude Haiku's live read of each new document (display-only).

import { CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from 'recharts';
import { COLORS } from '../../lib/colors';
import type { MacroViews } from '../../lib/types';
import Panel from '../shared/Panel';
import TooltipShell from '../charts/TooltipShell';
import DocLink from './DocLink';

export interface FomcDoc { meeting: string; released: string; index: number | null; z: number | null; chg: number | null; hawk: number; dove: number }
export interface FomcLlm { kind: string; meeting: string; released: string; stance: number; inflation_concern: string; labor_concern: string; guidance: string; quotes: string }
export interface FomcStance {
  latest_release: string;
  documents: Record<string, FomcDoc[]>;
  quotes: { kind: string; side: 'hawkish' | 'dovish'; sentence: string }[] | null;
  llm: FomcLlm[] | null;
}

const KIND_LABEL: Record<string, string> = { statement: 'Statement', minutes: 'Minutes', presconf: 'Press conference' };
const KIND_COLOR: Record<string, string> = { statement: COLORS.accent, minutes: COLORS.chartSecondary, presconf: COLORS.chartTertiary };
const axisTick = { fill: COLORS.textSecondary, fontSize: 10 };
const head = (t: string) => (
  <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase', marginBottom: 4 }}>{t}</div>
);
const signed = (x: number, dp = 1) => `${x >= 0 ? '+' : ''}${x.toFixed(dp)}`;
const word = (z: number) => (z > 1 ? 'Hawkish' : z > 0.4 ? 'Leaning hawkish' : z < -1 ? 'Dovish' : z < -0.4 ? 'Leaning dovish' : 'Balanced');
const stanceWord = (s: number) => ['Clearly dovish', 'Leaning dovish', 'Balanced', 'Leaning hawkish', 'Clearly hawkish'][s + 2];

function KindTile({ kind, docs, llm }: { kind: string; docs: FomcDoc[]; llm?: FomcLlm }) {
  const last = docs.at(-1);
  if (!last || last.z == null) return null;
  const z = last.z;
  const tone = z > 0.4 ? COLORS.negative : z < -0.4 ? COLORS.positive : COLORS.textPrimary;
  return (
    <div style={{ border: `1px solid ${COLORS.border}`, padding: '8px 12px', background: COLORS.bgPanel, flex: '1 1 200px' }}>
      <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase' }}>
        {KIND_LABEL[kind]} · {last.meeting}{kind === 'minutes' ? ` (out ${last.released})` : ''}
      </div>
      <div style={{ fontSize: 18, fontWeight: 700, color: tone, marginTop: 2 }}>{word(z)}</div>
      <div className="muted" style={{ fontSize: 10 }}>
        {signed(z, 1)} sd vs 2000+ · {last.hawk} hawkish / {last.dove} dovish sentences
        {last.chg != null ? ` · ${last.chg >= 0 ? '▲' : '▼'} ${signed(last.chg, 2)} vs previous` : ''}
      </div>
      {llm && (
        <div style={{ fontSize: 10, marginTop: 4, color: COLORS.textPrimary }}>
          Haiku: <span style={{ color: llm.stance > 0 ? COLORS.negative : llm.stance < 0 ? COLORS.positive : COLORS.textSecondary }}>{stanceWord(llm.stance)}</span>
        </div>
      )}
    </div>
  );
}

export default function FomcStancePanel({ views }: { views: MacroViews }) {
  const fs = (views as MacroViews & { fomc_stance?: FomcStance }).fomc_stance;
  const meth = views.methodology?.fomc_stance;
  if (!fs) return null;
  const kinds = ['statement', 'presconf', 'minutes'].filter((k) => fs.documents[k]?.length);
  const latestLlm = (k: string) => (fs.llm ?? []).filter((r) => r.kind === k).sort((a, b) => a.released.localeCompare(b.released)).at(-1);

  // One row per release date; each kind's z where it released, carried for the line.
  const rows = new Map<string, Record<string, number | string | null>>();
  for (const k of kinds) for (const d of fs.documents[k]) {
    const r = rows.get(d.released) ?? { date: d.released };
    r[k] = d.z;
    rows.set(d.released, r);
  }
  const chart = [...rows.values()].sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const years = chart.map((r) => String(r.date)).filter((d, i, a) => i === 0 || d.slice(0, 4) !== a[i - 1].slice(0, 4));
  const quotes = fs.quotes ?? [];

  return (
    <Panel title="FOMC Stance"
      subtitle={<>Hawkish vs dovish language in statements, minutes and the Chair&apos;s press conferences · latest {fs.latest_release} <DocLink m={meth} /></>}>
      <div className="stack">
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
          {kinds.map((k) => <KindTile key={k} kind={k} docs={fs.documents[k]} llm={latestLlm(k)} />)}
        </div>

        <div>
          {head('Stance over time · sd from each document type’s 2000+ mean · up = hawkish')}
          <ResponsiveContainer width="100%" height={230}>
            <ComposedChart data={chart} margin={{ top: 4, right: 10, bottom: 0, left: 0 }}>
              <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
              <XAxis dataKey="date" tick={axisTick} stroke={COLORS.border} ticks={years.filter((_, i) => i % 2 === 0)} tickFormatter={(d: string) => d.slice(0, 4)} />
              <YAxis tick={axisTick} stroke={COLORS.border} width={28} />
              <ReferenceLine y={0} stroke={COLORS.borderBright} />
              <Tooltip content={({ active, payload, label }) =>
                active && payload?.length ? (
                  <TooltipShell title={label}>
                    {payload.filter((p) => p.value != null).map((p) => (
                      <div key={String(p.dataKey)} style={{ color: p.color }}>{KIND_LABEL[String(p.dataKey)]}: {signed(Number(p.value), 2)}</div>
                    ))}
                  </TooltipShell>
                ) : null} />
              {kinds.map((k) => (
                <Line key={k} dataKey={k} stroke={KIND_COLOR[k]} strokeWidth={k === 'statement' ? 1.8 : 1.1}
                  strokeOpacity={k === 'statement' ? 1 : 0.7} dot={false} connectNulls isAnimationActive={false} />
              ))}
              <Scatter dataKey="statement" fill={KIND_COLOR.statement} isAnimationActive={false} />
            </ComposedChart>
          </ResponsiveContainer>
          <div className="muted" style={{ fontSize: 9 }}>
            {kinds.map((k) => <span key={k} style={{ marginRight: 12 }}><span style={{ color: KIND_COLOR[k] }}>━</span> {KIND_LABEL[k]}</span>)}
          </div>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(380px, 1fr))', gap: 16 }}>
          <div>
            {head('Claude Haiku on the latest documents')}
            {(fs.llm ?? []).length === 0 && <div className="muted" style={{ fontSize: 10 }}>No live reads yet.</div>}
            {[...(fs.llm ?? [])].sort((a, b) => b.released.localeCompare(a.released)).slice(0, 4).map((r) => (
              <div key={`${r.kind}${r.meeting}`} style={{ fontSize: 10, padding: '5px 0', borderBottom: `1px solid ${COLORS.border}` }}>
                <div>
                  <span style={{ color: COLORS.textPrimary, fontWeight: 700 }}>{KIND_LABEL[r.kind]} {r.meeting}</span>
                  <span style={{ marginLeft: 8, color: r.stance > 0 ? COLORS.negative : r.stance < 0 ? COLORS.positive : COLORS.textSecondary }}>{stanceWord(r.stance)}</span>
                  <span className="muted"> · inflation concern {r.inflation_concern} · labor concern {r.labor_concern}</span>
                </div>
                <div style={{ color: COLORS.textPrimary, marginTop: 2 }}>{r.guidance}</div>
                {r.quotes && <div className="muted" style={{ marginTop: 2 }}>&ldquo;{r.quotes.split(' | ').join('” · “')}&rdquo;</div>}
              </div>
            ))}
          </div>
          <div>
            {head('Sentences behind the score · latest of each document type')}
            {quotes.map((q, i) => (
              <div key={i} style={{ fontSize: 10, padding: '4px 0', borderBottom: `1px solid ${COLORS.border}` }}>
                <span style={{ color: q.side === 'hawkish' ? COLORS.negative : COLORS.positive, fontWeight: 700 }}>{q.side}</span>
                <span className="muted"> · {KIND_LABEL[q.kind]} · </span>
                <span style={{ color: COLORS.textPrimary }}>{q.sentence}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </Panel>
  );
}
