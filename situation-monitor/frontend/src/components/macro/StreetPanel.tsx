// Street — what forecasters, the market and research houses expect, beside our models.
//
// Top: one block per question (policy rate, unemployment, growth, inflation, recession
// odds…). Every read is a row; the strip on the right puts them on one scale so the
// distance between the street and macrobot is visible at a glance. Backend: /api/consensus
// (data/consensus.py), fed by tcred-data's consensus sources.
//
// Bottom: the view extracted from each recent piece of bank and manager research
// (/api/street/views; tcred-data's house_views job reads the piece and stores its call,
// stance, horizon, forecasts, reasoning and risks).

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { getConsensus, getStreetViews } from '../../lib/api';
import { COLORS } from '../../lib/colors';
import Panel from '../shared/Panel';
import LoadingCursor from '../shared/LoadingCursor';

export interface ConsensusRead {
  id: string; source: string; date: string; value: number;
  comparable?: number; age_days?: number; change_from_previous?: number; previous_date?: string;
  middle_half?: [number, number]; model_disagreement_1sd?: number;
}
export interface ConsensusTopic {
  topic: string; question: string; unit: string;
  street?: ConsensusRead[]; models?: ConsensusRead[];
  model_minus_street?: number; model_inside_street_middle_half?: boolean; note?: string;
}
export interface Consensus { available: boolean; how_to_read?: string; topics: ConsensusTopic[] }
export interface HouseView {
  id: string; source: string; title: string; url: string; date: string;
  house?: string | null; speaker?: string | null; topics?: string[]; call: string;
  stance: 'bullish' | 'bearish' | 'neutral' | 'mixed'; horizon?: string | null;
  forecasts?: { what: string; value: string; by?: string | null }[];
  reasoning?: string | null; risks?: string | null; versus_consensus?: string;
}

const STREET = COLORS.chartSecondary;
const MODEL = COLORS.accent;
const shown = (r: ConsensusRead) => r.comparable ?? r.value;
const fmt = (x: number) => (Math.abs(x) >= 100 ? x.toFixed(0) : x.toFixed(2));
const signed = (x: number) => `${x >= 0 ? '+' : ''}${fmt(x)}`;
const head = (t: string) => (
  <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase', marginBottom: 4 }}>{t}</div>
);

// All of a topic's reads on one scale: street as ticks (with the survey's middle half as a
// band), our models as diamonds (with ±1 sd of model disagreement as a whisker).
type FullTopic = ConsensusTopic & { street: ConsensusRead[]; models: ConsensusRead[] };

function Strip({ topic }: { topic: FullTopic }) {
  const pts: number[] = [];
  for (const r of topic.street) { pts.push(shown(r)); if (r.middle_half) pts.push(...r.middle_half); }
  for (const r of topic.models) {
    pts.push(shown(r));
    if (r.model_disagreement_1sd != null) pts.push(shown(r) - r.model_disagreement_1sd, shown(r) + r.model_disagreement_1sd);
  }
  if (pts.length < 2) return null;
  const lo = Math.min(...pts), hi = Math.max(...pts);
  const pad = (hi - lo || 1) * 0.08;
  const W = 260, H = 34, x = (v: number) => 6 + ((v - (lo - pad)) / (hi - lo + 2 * pad)) * (W - 12);
  return (
    <svg width={W} height={H} role="img" aria-label={`${topic.question}: street and model reads on one scale`}>
      <line x1={6} x2={W - 6} y1={16} y2={16} stroke={COLORS.border} />
      {topic.street.map((r) => r.middle_half && (
        <rect key={`b${r.id}`} x={x(r.middle_half[0])} width={Math.max(x(r.middle_half[1]) - x(r.middle_half[0]), 1)}
          y={11} height={10} fill={STREET} opacity={0.18} />
      ))}
      {topic.models.map((r) => r.model_disagreement_1sd != null && (
        <line key={`w${r.id}`} x1={x(shown(r) - r.model_disagreement_1sd)} x2={x(shown(r) + r.model_disagreement_1sd)}
          y1={16} y2={16} stroke={MODEL} strokeWidth={2} opacity={0.55} />
      ))}
      {topic.street.map((r) => (
        <line key={r.id} x1={x(shown(r))} x2={x(shown(r))} y1={8} y2={24} stroke={STREET} strokeWidth={2}>
          <title>{`${r.source}: ${fmt(shown(r))}`}</title>
        </line>
      ))}
      {topic.models.map((r) => (
        <path key={r.id} d={`M${x(shown(r))} 10 l5 6 l-5 6 l-5 -6 z`} fill={MODEL}>
          <title>{`${r.source}: ${fmt(shown(r))}`}</title>
        </path>
      ))}
      <text x={6} y={33} fontSize={9} fill={COLORS.textSecondary}>{fmt(lo)}</text>
      <text x={W - 6} y={33} fontSize={9} fill={COLORS.textSecondary} textAnchor="end">{fmt(hi)}</text>
    </svg>
  );
}

function ReadRow({ r, side, unit }: { r: ConsensusRead; side: 'street' | 'model'; unit: string }) {
  const stale = (r.age_days ?? 0) > 60;
  return (
    <tr>
      <td style={{ width: 54, color: side === 'street' ? STREET : MODEL, fontSize: 9, letterSpacing: '0.1em' }}>
        {side === 'street' ? 'STREET' : 'OURS'}
      </td>
      <td>{r.source}</td>
      <td style={{ textAlign: 'right', fontWeight: 700, color: COLORS.textPrimary, whiteSpace: 'nowrap' }}>
        {fmt(shown(r))}{unit.startsWith('%') ? '%' : ''}
      </td>
      <td className="muted" style={{ whiteSpace: 'nowrap' }}>
        {r.middle_half ? `middle half ${fmt(r.middle_half[0])}–${fmt(r.middle_half[1])}`
          : r.model_disagreement_1sd != null ? `models disagree ±${fmt(r.model_disagreement_1sd)}` : ''}
      </td>
      <td className="muted" style={{ whiteSpace: 'nowrap' }}>
        {r.change_from_previous != null && r.change_from_previous !== 0 ? `${signed(r.change_from_previous)} since ${r.previous_date}` : ''}
      </td>
      <td style={{ whiteSpace: 'nowrap', color: stale ? COLORS.negative : COLORS.textSecondary }}>
        {r.date}{r.age_days != null ? ` · ${r.age_days}d old` : ''}
      </td>
    </tr>
  );
}

function TopicBlock({ topic }: { topic: FullTopic }) {
  const gap = topic.model_minus_street;
  const inside = topic.model_inside_street_middle_half;
  return (
    <div style={{ borderTop: `1px solid ${COLORS.border}`, padding: '10px 0' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
        <div>
          <div style={{ fontSize: 12, fontWeight: 700, color: COLORS.textPrimary }}>{topic.question}</div>
          <div style={{ fontSize: 10 }}>
            <span className="muted">{topic.unit}</span>
            {gap != null && (
              <span style={{ marginLeft: 10, color: inside === false ? COLORS.accent : COLORS.textSecondary }}>
                our model is {signed(gap)} vs the street
                {inside === true ? ' · inside the street’s middle half' : inside === false ? ' · outside the street’s middle half' : ''}
              </span>
            )}
          </div>
        </div>
        <Strip topic={topic} />
      </div>
      <table className="data-table" style={{ marginTop: 6, fontSize: 10 }}>
        <tbody>
          {topic.street.map((r) => <ReadRow key={r.id} r={r} side="street" unit={topic.unit} />)}
          {topic.models.map((r) => <ReadRow key={r.id} r={r} side="model" unit={topic.unit} />)}
        </tbody>
      </table>
      {topic.note && <div className="muted" style={{ fontSize: 9, marginTop: 4 }}>{topic.note}</div>}
    </div>
  );
}

const STANCE_COLOR: Record<HouseView['stance'], string> = {
  bullish: COLORS.positive, bearish: COLORS.negative, neutral: COLORS.textSecondary, mixed: COLORS.textSecondary,
};

function ViewCard({ v }: { v: HouseView }) {
  const [open, setOpen] = useState(false);
  const forecasts = v.forecasts ?? [];
  return (
    <div style={{ borderTop: `1px solid ${COLORS.border}`, padding: '8px 0', fontSize: 11 }}>
      <div className="muted" style={{ fontSize: 9, letterSpacing: '0.08em', textTransform: 'uppercase' }}>
        {v.date} · {v.house ?? v.source}{v.speaker ? ` · ${v.speaker}` : ''}
        <span style={{ color: STANCE_COLOR[v.stance], marginLeft: 8 }}>{v.stance}</span>
        {v.horizon ? <span style={{ marginLeft: 8 }}>{v.horizon}</span> : null}
        {v.versus_consensus && v.versus_consensus !== 'not stated'
          ? <span style={{ marginLeft: 8, color: COLORS.accent }}>{v.versus_consensus} consensus</span> : null}
      </div>
      <div style={{ color: COLORS.textPrimary, marginTop: 2 }}>{v.call}</div>
      <div style={{ marginTop: 3 }}>
        <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
          style={{ background: 'none', border: 'none', padding: 0, color: COLORS.accent, cursor: 'pointer', fontSize: 10, fontFamily: 'inherit' }}>
          {open ? '− less' : `+ reasoning${forecasts.length ? ` and ${forecasts.length} forecast${forecasts.length > 1 ? 's' : ''}` : ''}`}
        </button>
        <a href={v.url} target="_blank" rel="noreferrer" className="muted" style={{ marginLeft: 12, fontSize: 10 }}>{v.title} ↗</a>
      </div>
      {open && (
        <div style={{ marginTop: 6, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: 14, fontSize: 10 }}>
          <div>
            {v.reasoning && <>{head('Reasoning')}<div>{v.reasoning}</div></>}
            {v.risks && <div style={{ marginTop: 6 }}>{head('What would prove it wrong')}<div>{v.risks}</div></div>}
          </div>
          {forecasts.length > 0 && (
            <div>
              {head('Forecasts as stated')}
              {forecasts.map((f) => (
                <div key={f.what} style={{ display: 'flex', justifyContent: 'space-between', gap: 12, padding: '2px 0', borderBottom: `1px solid ${COLORS.border}` }}>
                  <span>{f.what}</span>
                  <span style={{ color: COLORS.textPrimary, textAlign: 'right' }}>{f.value}{f.by ? <span className="muted"> · {f.by}</span> : null}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function StreetPanel() {
  const consensus = useQuery({ queryKey: ['consensus'], queryFn: () => getConsensus().then((r) => r.data), staleTime: 15 * 60_000 });
  const views = useQuery({ queryKey: ['streetViews'], queryFn: () => getStreetViews().then((r) => r.data.views), staleTime: 15 * 60_000 });
  const [house, setHouse] = useState<string>('all');
  const all = views.data ?? [];
  const houses = [...new Set(all.map((v) => v.source))].sort();
  const list = house === 'all' ? all : all.filter((v) => v.source === house);

  return (
    <>
      <Panel title="Street vs Our Models"
        subtitle={<>surveys of forecasters, market pricing and the Fed&apos;s own projections beside macrobot · <span style={{ color: STREET }}>┃</span> street <span style={{ color: MODEL }}>◆</span> ours · band = the survey&apos;s middle half</>}>
        {consensus.isLoading ? <LoadingCursor /> : !consensus.data?.available ? (
          <div className="muted" style={{ fontSize: 11 }}>No consensus series in the store yet (tcred-data jobs spf, nyfed_sme, fed_mpt, fed_sep).</div>
        ) : (
          <div>
            <div className="muted" style={{ fontSize: 10, marginBottom: 8 }}>
              Each read is dated when the view was given, so an old survey is flagged in red. Sources define things
              differently; the note under a block says how.
            </div>
            {consensus.data.topics.map((t) => (
              <TopicBlock key={t.topic} topic={{ ...t, street: t.street ?? [], models: t.models ?? [] }} />
            ))}
          </div>
        )}
      </Panel>

      <Panel title="House Views"
        subtitle="the call in each recent piece of bank and manager research, extracted by a model from the published text"
        actions={houses.length > 1 ? (
          <select value={house} onChange={(e) => setHouse(e.target.value)} aria-label="Filter by house"
            style={{ background: COLORS.bgPanel, color: COLORS.textPrimary, border: `1px solid ${COLORS.border}`, fontSize: 10, fontFamily: 'inherit' }}>
            <option value="all">All houses</option>
            {houses.map((h) => <option key={h} value={h}>{h}</option>)}
          </select>
        ) : undefined}>
        {views.isLoading ? <LoadingCursor /> : list.length === 0 ? (
          <div className="muted" style={{ fontSize: 11 }}>No extracted views yet (tcred-data job house_views).</div>
        ) : list.map((v) => <ViewCard key={v.id} v={v} />)}
      </Panel>
    </>
  );
}
