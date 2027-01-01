// Street — what forecasters, the market and research houses expect, beside our models.
//
// Top: one card per question (policy rate, unemployment, growth, inflation, recession
// odds…), grouped by region. Every read is a line with its marker on the card's shared
// scale, so the distance between the street and macrobot is visible at a glance. Backend: /api/consensus
// (data/consensus.py), fed by tcred-data's consensus sources.
//
// Bottom: the view extracted from each recent piece of bank and manager research
// (/api/street/views; tcred-data's house_views job reads the piece and stores its call,
// stance, horizon, forecasts, reasoning and risks).

import { useState } from 'react';
import type React from 'react';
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
const label = (t: string, color: string = COLORS.textSecondary) => (
  <div style={{ fontSize: 10, letterSpacing: '0.1em', textTransform: 'uppercase', color, margin: '10px 0 4px' }}>{t}</div>
);
const CARD: React.CSSProperties = {
  border: `1px solid ${COLORS.border}`, borderRadius: 4, padding: '12px 14px', background: 'rgba(255,255,255,0.015)',
};
const GRID = (min: number): React.CSSProperties => ({
  display: 'grid', gridTemplateColumns: `repeat(auto-fill, minmax(min(${min}px, 100%), 1fr))`, gap: 12, alignItems: 'start',
});

type FullTopic = ConsensusTopic & { street: ConsensusRead[]; models: ConsensusRead[] };
type Scale = (v: number) => number;   // value -> percent across the track

// One scale per topic, shared by every row in the card, so positions compare down the card.
function scaleFor(topic: FullTopic): Scale {
  const pts: number[] = [];
  for (const r of topic.street) { pts.push(shown(r)); if (r.middle_half) pts.push(...r.middle_half); }
  for (const r of topic.models) {
    pts.push(shown(r));
    if (r.model_disagreement_1sd != null) pts.push(shown(r) - r.model_disagreement_1sd, shown(r) + r.model_disagreement_1sd);
  }
  const lo = Math.min(...pts), hi = Math.max(...pts);
  const pad = (hi - lo || 1) * 0.12;
  return (v) => Math.min(100, Math.max(0, ((v - (lo - pad)) / (hi - lo + 2 * pad)) * 100));
}

// A read is one line: who said it (and when), where it sits on the card's scale, the number.
function ReadRow({ r, side, unit, x }: { r: ConsensusRead; side: 'street' | 'model'; unit: string; x: Scale }) {
  const color = side === 'street' ? STREET : MODEL;
  const stale = (r.age_days ?? 0) > 60;
  const v = shown(r);
  const band: [number, number] | null = r.middle_half
    ?? (r.model_disagreement_1sd != null ? [v - r.model_disagreement_1sd, v + r.model_disagreement_1sd] : null);
  const range = r.middle_half ? `middle half of forecasters ${fmt(r.middle_half[0])} to ${fmt(r.middle_half[1])}`
    : r.model_disagreement_1sd != null ? `models disagree by ±${fmt(r.model_disagreement_1sd)}` : '';
  const moved = r.change_from_previous != null && r.change_from_previous !== 0
    ? `${signed(r.change_from_previous)} vs prior` : '';
  const movedFull = moved ? `${signed(r.change_from_previous as number)} since ${r.previous_date}` : '';
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 110px 62px', gap: 10, alignItems: 'center', padding: '5px 0' }}
      title={[range, movedFull].filter(Boolean).join(' · ') || undefined}>
      <div style={{ minWidth: 0 }}>
        <div style={{ fontSize: 12, color: COLORS.textPrimary, lineHeight: 1.35 }}>{r.source}</div>
        <div style={{ fontSize: 10, color: COLORS.textSecondary, whiteSpace: 'nowrap' }}>
          <span style={{ color: stale ? COLORS.negative : undefined }}>
            {r.date}{r.age_days != null ? ` · ${r.age_days}d old` : ''}
          </span>
          {moved ? ` · ${moved}` : ''}
        </div>
      </div>
      <div style={{ position: 'relative', height: 14 }} aria-hidden="true">
        <div style={{ position: 'absolute', left: 0, right: 0, top: 6.5, height: 1, background: COLORS.border }} />
        {band && (
          <div style={{ position: 'absolute', top: 3, height: 8, borderRadius: 2, background: color, opacity: 0.22,
            left: `${x(band[0])}%`, width: `${Math.max(x(band[1]) - x(band[0]), 1)}%` }} />
        )}
        <div style={{ position: 'absolute', top: 2, width: 10, height: 10, marginLeft: -5, left: `${x(v)}%`, background: color,
          borderRadius: side === 'street' ? '50%' : 1, transform: side === 'street' ? undefined : 'rotate(45deg) scale(0.8)' }} />
      </div>
      <div style={{ textAlign: 'right', fontSize: 14, fontWeight: 700, color: COLORS.textPrimary, fontVariantNumeric: 'tabular-nums' }}>
        {fmt(v)}{unit.startsWith('%') ? '%' : ''}
      </div>
    </div>
  );
}

function TopicCard({ topic }: { topic: FullTopic }) {
  const gap = topic.model_minus_street;
  const inside = topic.model_inside_street_middle_half;
  const x = scaleFor(topic);
  return (
    <div style={CARD}>
      <div style={{ fontSize: 13, fontWeight: 700, color: COLORS.textPrimary, lineHeight: 1.35 }}>{topic.question}</div>
      <div style={{ fontSize: 10, color: COLORS.textSecondary, marginTop: 2 }}>{topic.unit}</div>
      {gap != null && (
        <div style={{ marginTop: 8, fontSize: 12, color: inside === false ? COLORS.accent : COLORS.textPrimary }}>
          Our model is <strong>{signed(gap)}</strong> against the street
          <span style={{ color: COLORS.textSecondary }}>
            {inside === true ? ' · inside the range most forecasters gave' : inside === false ? ' · outside the range most forecasters gave' : ''}
          </span>
        </div>
      )}
      {topic.street.length > 0 && label('Street', STREET)}
      {topic.street.map((r) => <ReadRow key={r.id} r={r} side="street" unit={topic.unit} x={x} />)}
      {topic.models.length > 0 && label('Ours', MODEL)}
      {topic.models.map((r) => <ReadRow key={r.id} r={r} side="model" unit={topic.unit} x={x} />)}
      {topic.note && (
        <div style={{ fontSize: 10, color: COLORS.textSecondary, marginTop: 8, paddingTop: 8, borderTop: `1px solid ${COLORS.border}`, lineHeight: 1.5 }}>
          {topic.note}
        </div>
      )}
    </div>
  );
}

// Topic ids carry their region as a prefix (ea_, uk_); everything else is the United States.
const REGIONS: { name: string; match: (id: string) => boolean }[] = [
  { name: 'United States', match: (id) => !/^(ea|uk)_/.test(id) },
  { name: 'Euro area', match: (id) => id.startsWith('ea_') },
  { name: 'United Kingdom', match: (id) => id.startsWith('uk_') },
];

const STANCE_COLOR: Record<HouseView['stance'], string> = {
  bullish: COLORS.positive, bearish: COLORS.negative, neutral: COLORS.textSecondary, mixed: COLORS.textSecondary,
};
const chip = (text: string, color: string) => (
  <span style={{ border: `1px solid ${color}`, color, borderRadius: 3, padding: '1px 6px', fontSize: 10, letterSpacing: '0.06em', textTransform: 'uppercase', whiteSpace: 'nowrap' }}>{text}</span>
);

function ViewCard({ v }: { v: HouseView }) {
  const [open, setOpen] = useState(false);
  const forecasts = v.forecasts ?? [];
  const more = Boolean(v.reasoning || v.risks || forecasts.length);
  return (
    <div style={CARD}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 10 }}>
        <div style={{ fontSize: 12, fontWeight: 700, color: COLORS.textPrimary }}>
          {v.house ?? v.source}
          {v.speaker ? <span style={{ fontWeight: 400, color: COLORS.textSecondary }}> · {v.speaker}</span> : null}
        </div>
        <div style={{ fontSize: 10, color: COLORS.textSecondary, whiteSpace: 'nowrap' }}>{v.date}</div>
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 6 }}>
        {chip(v.stance, STANCE_COLOR[v.stance])}
        {v.horizon ? chip(v.horizon, COLORS.textSecondary) : null}
        {v.versus_consensus && v.versus_consensus !== 'not stated' ? chip(`${v.versus_consensus} consensus`, COLORS.accent) : null}
      </div>
      <div style={{ fontSize: 13, lineHeight: 1.55, color: COLORS.textPrimary, marginTop: 8 }}>{v.call}</div>
      {open && (
        <div style={{ fontSize: 12, lineHeight: 1.55 }}>
          {v.reasoning && <>{label('Reasoning')}<div>{v.reasoning}</div></>}
          {v.risks && <>{label('What would prove it wrong')}<div>{v.risks}</div></>}
          {forecasts.length > 0 && (
            <>
              {label('Forecasts as stated')}
              {forecasts.map((f) => (
                <div key={f.what} style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) auto', gap: 12, padding: '4px 0', borderTop: `1px solid ${COLORS.border}` }}>
                  <span>{f.what}</span>
                  <span style={{ color: COLORS.textPrimary, textAlign: 'right', fontWeight: 700 }}>
                    {f.value}{f.by ? <span style={{ fontWeight: 400, color: COLORS.textSecondary }}> · {f.by}</span> : null}
                  </span>
                </div>
              ))}
            </>
          )}
        </div>
      )}
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, marginTop: 10, fontSize: 11 }}>
        {more ? (
          <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
            style={{ background: 'none', border: 'none', padding: 0, color: COLORS.accent, cursor: 'pointer', fontSize: 11, fontFamily: 'inherit', whiteSpace: 'nowrap' }}>
            {open ? 'Show less' : 'Show reasoning'}
          </button>
        ) : <span />}
        <a href={v.url} target="_blank" rel="noreferrer" title={v.title}
          style={{ color: COLORS.textSecondary, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', minWidth: 0 }}>{v.title} ↗</a>
      </div>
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
  const topics: FullTopic[] = (consensus.data?.topics ?? []).map((t) => ({ ...t, street: t.street ?? [], models: t.models ?? [] }));

  return (
    <>
      <Panel title="Street vs Our Models"
        subtitle="surveys of forecasters, market pricing and central banks' own projections beside macrobot">
        {consensus.isLoading ? <LoadingCursor /> : !consensus.data?.available ? (
          <div className="muted" style={{ fontSize: 12 }}>No consensus series in the store yet (tcred-data jobs spf, nyfed_sme, fed_mpt, fed_sep).</div>
        ) : (
          <div>
            <div style={{ fontSize: 11, color: COLORS.textSecondary, lineHeight: 1.6, maxWidth: 820 }}>
              <span style={{ color: STREET }}>●</span> street &nbsp; <span style={{ color: MODEL }}>◆</span> ours &nbsp;·&nbsp; the
              shaded bar is the range the middle half of forecasters gave, or how far our models disagree. Markers in a card
              share one scale. Each read is dated when the view was given; one older than 60 days is in red.
            </div>
            {REGIONS.map((region) => {
              const rows = topics.filter((t) => region.match(t.topic));
              if (!rows.length) return null;
              return (
                <section key={region.name}>
                  <h3 style={{ fontSize: 11, letterSpacing: '0.14em', textTransform: 'uppercase', color: COLORS.textPrimary, margin: '18px 0 8px' }}>{region.name}</h3>
                  <div style={GRID(400)}>{rows.map((t) => <TopicCard key={t.topic} topic={t} />)}</div>
                </section>
              );
            })}
          </div>
        )}
      </Panel>

      <Panel title="House Views"
        subtitle="the call in each recent piece of bank and manager research, extracted by a model from the published text"
        actions={houses.length > 1 ? (
          <select value={house} onChange={(e) => setHouse(e.target.value)} aria-label="Filter by house"
            style={{ background: COLORS.bgPanel, color: COLORS.textPrimary, border: `1px solid ${COLORS.border}`, fontSize: 11, fontFamily: 'inherit', width: 'auto' }}>
            <option value="all">All houses</option>
            {houses.map((h) => <option key={h} value={h}>{h}</option>)}
          </select>
        ) : undefined}>
        {views.isLoading ? <LoadingCursor /> : list.length === 0 ? (
          <div className="muted" style={{ fontSize: 12 }}>No extracted views yet (tcred-data job house_views).</div>
        ) : <div style={GRID(440)}>{list.map((v) => <ViewCard key={v.id} v={v} />)}</div>}
      </Panel>
    </>
  );
}
