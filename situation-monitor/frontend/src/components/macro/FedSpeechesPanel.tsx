// Fed speeches — macrobot `fed_speeches`.
//
// Board speeches (Chair, Vice Chairs, Governors) between meetings, scored with
// the same hawk/dove word list as FOMC statements. Tiles = Board stance over the
// last 45 days, disagreement, the Chair's latest; bars = who is hawkish and who
// is dovish lately; line = stance and disagreement over time; list = latest
// policy speeches, with Claude Haiku's live read where available.

import { Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { COLORS } from '../../lib/colors';
import type { MacroViews } from '../../lib/types';
import Panel from '../shared/Panel';
import TooltipShell from '../charts/TooltipShell';
import DocLink from './DocLink';

export interface SpeechRow { date: string; speaker: string; chair: boolean; title: string | null; index: number; hawk: number; dove: number }
export interface SpeechWeek { date: string; stance_45d: number | null; dispersion_45d: number | null; n_45d: number | null; chair: number | null; stance_z: number | null }
export interface FedSpeeches {
  recent: SpeechRow[];
  history: SpeechWeek[] | null;
  speakers: { speaker: string; n: number; stance: number; last: string; chair: boolean }[] | null;
  llm: { kind: string; meeting: string; stance: number; guidance: string; quotes: string }[] | null;
}

const axisTick = { fill: COLORS.textSecondary, fontSize: 10 };
const head = (t: string) => (
  <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase', marginBottom: 4 }}>{t}</div>
);
const signed = (x: number, dp = 2) => `${x >= 0 ? '+' : ''}${x.toFixed(dp)}`;
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const toneColor = (v: number) => (v > 0.15 ? COLORS.negative : v < -0.15 ? COLORS.positive : COLORS.textSecondary);

function Tile({ label, value, sub, color }: { label: string; value: string; sub?: string; color?: string }) {
  return (
    <div style={{ border: `1px solid ${COLORS.border}`, padding: '8px 12px', flex: '1 1 160px', background: COLORS.bgPanel }}>
      <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase' }}>{label}</div>
      <div style={{ fontSize: 18, fontWeight: 700, marginTop: 2, color: color ?? COLORS.textPrimary }}>{value}</div>
      {sub && <div className="muted" style={{ fontSize: 10, marginTop: 2 }}>{sub}</div>}
    </div>
  );
}

export default function FedSpeechesPanel({ views }: { views: MacroViews }) {
  const fs = (views as MacroViews & { fed_speeches?: FedSpeeches }).fed_speeches;
  const meth = views.methodology?.fed_speeches;
  if (!fs) return null;
  const hist = fs.history ?? [];
  const last = hist.at(-1);
  const disp = hist.map((h) => h.dispersion_45d).filter((v): v is number => v != null);
  const dispMean = disp.reduce((a, b) => a + b, 0) / Math.max(disp.length, 1);
  const speakers = fs.speakers ?? [];
  const llmBy = new Map((fs.llm ?? []).map((r) => [`${r.kind.replace('speech:', '').replace(/[a-z]$/, '')}|${r.meeting.slice(0, 10)}`, r]));
  const recent = [...fs.recent].reverse().slice(0, 12);
  const years = hist.map((h) => h.date).filter((d, i, a) => i === 0 || d.slice(0, 4) !== a[i - 1].slice(0, 4));

  return (
    <Panel title="Fed Speeches"
      subtitle={<>Chair, Vice Chairs and Governors between meetings · same hawk/dove scoring as statements <DocLink m={meth} /></>}>
      <div className="stack">
        {last && (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
            <Tile label="Board stance · last 45 days" value={last.stance_z == null ? '—' : `${signed(last.stance_z, 1)} sd`}
              color={last.stance_z != null ? toneColor(last.stance_z / 3) : undefined}
              sub={`${last.n_45d ?? 0} policy speeches · index ${last.stance_45d == null ? '—' : signed(last.stance_45d)}`} />
            <Tile label="Disagreement" value={last.dispersion_45d == null ? '—' : last.dispersion_45d.toFixed(2)}
              color={last.dispersion_45d != null && last.dispersion_45d > dispMean * 1.3 ? COLORS.accent : undefined}
              sub={`spread of speakers' stance · usual ${dispMean.toFixed(2)}`} />
            <Tile label="Chair's latest speech" value={last.chair == null ? '—' : signed(last.chair)}
              color={last.chair != null ? toneColor(last.chair) : undefined} sub="hawkish − dovish share of scored sentences" />
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(400px, 1fr))', gap: 16 }}>
          <div>
            {head('Who sounds hawkish · average stance, last 120 days')}
            <ResponsiveContainer width="100%" height={Math.max(140, speakers.length * 24)}>
              <BarChart data={speakers.map((s) => ({ ...s, name: cap(s.speaker) + (s.chair ? ' (Chair)' : '') }))} layout="vertical" margin={{ top: 0, right: 16, bottom: 0, left: 0 }}>
                <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" horizontal={false} />
                <XAxis type="number" tick={axisTick} stroke={COLORS.border} domain={[-1, 1]} />
                <YAxis type="category" dataKey="name" tick={axisTick} stroke={COLORS.border} width={110} interval={0} />
                <ReferenceLine x={0} stroke={COLORS.borderBright} />
                <Tooltip content={({ active, payload }) => {
                  const p = payload?.[0]?.payload as (typeof speakers)[number] | undefined;
                  return active && p ? (
                    <TooltipShell title={cap(p.speaker)}><div>{signed(p.stance)} · {p.n} speeches · last {p.last}</div></TooltipShell>
                  ) : null;
                }} />
                <Bar dataKey="stance" isAnimationActive={false}>
                  {speakers.map((s) => <Cell key={s.speaker} fill={toneColor(s.stance)} stroke={s.chair ? COLORS.accent : undefined} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div>
            {head('Board stance (sd) and disagreement over time · weekly')}
            <ResponsiveContainer width="100%" height={220}>
              <ComposedChart data={hist} margin={{ top: 4, right: 10, bottom: 0, left: 0 }}>
                <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
                <XAxis dataKey="date" tick={axisTick} stroke={COLORS.border} ticks={years.filter((_, i) => i % 2 === 0)} tickFormatter={(d: string) => d.slice(0, 4)} />
                <YAxis yAxisId="z" tick={axisTick} stroke={COLORS.border} width={28} />
                <YAxis yAxisId="d" orientation="right" tick={axisTick} stroke={COLORS.border} width={30} />
                <ReferenceLine yAxisId="z" y={0} stroke={COLORS.borderBright} />
                <Tooltip content={({ active, payload, label }) =>
                  active && payload?.length ? (
                    <TooltipShell title={label}>
                      {payload.map((p) => <div key={String(p.dataKey)} style={{ color: p.color }}>{p.name}: {p.value == null ? '—' : Number(p.value).toFixed(2)}</div>)}
                    </TooltipShell>
                  ) : null} />
                <Line yAxisId="z" dataKey="stance_z" name="Stance (sd)" stroke={COLORS.accent} dot={false} strokeWidth={1.6} connectNulls isAnimationActive={false} />
                <Line yAxisId="d" dataKey="dispersion_45d" name="Disagreement" stroke={COLORS.chartSecondary} dot={false} strokeWidth={1} strokeOpacity={0.8} connectNulls isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
            <div className="muted" style={{ fontSize: 9 }}>
              <span style={{ color: COLORS.accent }}>━</span> stance, left axis · <span style={{ color: COLORS.chartSecondary }}>━</span> disagreement, right axis
            </div>
          </div>
        </div>

        <div>
          {head('Latest policy speeches')}
          {recent.map((r) => {
            const llm = llmBy.get(`${r.speaker}|${r.date}`);
            return (
              <div key={`${r.speaker}${r.date}`} style={{ display: 'grid', gridTemplateColumns: '84px 110px 52px 1fr', gap: 8, fontSize: 10, padding: '4px 0', borderBottom: `1px solid ${COLORS.border}` }}>
                <span className="muted">{r.date}</span>
                <span style={{ color: COLORS.textPrimary, fontWeight: r.chair ? 700 : 400 }}>{cap(r.speaker)}{r.chair ? ' (Chair)' : ''}</span>
                <span style={{ color: toneColor(r.index), fontWeight: 700 }}>{signed(r.index)}</span>
                <span>
                  <span style={{ color: COLORS.textPrimary }}>{r.title}</span>
                  {llm && <span className="muted"> · Haiku {signed(llm.stance, 0)}: {llm.guidance}</span>}
                </span>
              </div>
            );
          })}
        </div>
      </div>
    </Panel>
  );
}
