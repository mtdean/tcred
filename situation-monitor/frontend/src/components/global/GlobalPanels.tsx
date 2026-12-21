// Global credit-cycle panels (Global tab), all fed by one payload:
// GET /api/global/overview (backend/data/global_macro.py).
//
//   GlobalHeatmap   countries × measures, each cell tinted by its percentile
//                   in that country's own history (oriented: 100 = hottest)
//   CycleClock      credit-to-GDP gap level vs its 4-quarter change — the BIS
//                   credit-cycle quadrants
//   RegionalSpreads ICE BofA HY / EM corporate OAS by region (3y on FRED)
//   CountryDetail   quarterly history of every measure for one country

import { Fragment, useMemo, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from 'recharts';
import { COLORS } from '../../lib/colors';
import { fmtDate, yearTicks } from '../../lib/utils';
import type {
  GlobalCell,
  GlobalCountry,
  GlobalMetric,
  GlobalMetricGroup,
  GlobalOverview,
  GlobalPhase,
  MacrobotPhase,
  GlobalSecuritisation,
} from '../../lib/types';
import Panel from '../shared/Panel';
import RangeToggle from '../shared/RangeToggle';
import TooltipShell from '../charts/TooltipShell';

// ── Shared formatting ───────────────────────────────────────────────────────
const REGION_COLOR: Record<string, string> = {
  Americas: COLORS.chartSecondary,
  Europe: COLORS.accent,
  'Asia-Pacific': COLORS.chartTertiary,
  'Latin America': '#e84393',
  EM: COLORS.chart6mo,
};

// Credit-gap quadrant (BIS): build-up only. Labelled by what it measures so it
// is not mistaken for the cycle phase, which comes from macrobot (stress-aware).
// `title` is the plain-English name shown in the clock's corners; `label` is the technical tag.
const PHASE_META: Record<GlobalPhase, { label: string; title: string; color: string; blurb: string }> = {
  late: { label: 'ABOVE TREND ↑', title: 'BOOM · credit hot and still building', color: 'var(--negative)', blurb: 'Credit gap above trend and still rising' },
  downturn: { label: 'ABOVE TREND ↓', title: 'TURNING · excess credit unwinding', color: 'var(--warning)', blurb: 'Credit gap above trend, now falling' },
  deleveraging: { label: 'BELOW TREND ↓', title: 'DELEVERAGING · credit still shrinking', color: COLORS.neutral, blurb: 'Credit gap below trend and still falling' },
  recovery: { label: 'BELOW TREND ↑', title: 'RECOVERY · rebuilding from a low base', color: 'var(--positive)', blurb: 'Credit gap below trend, rebuilding' },
};

// macrobot cycle phase (global_credit_cycle): realised stress first, then build-up.
const MACRO_PHASE_COLOR: Record<MacrobotPhase, string> = {
  recovery: COLORS.chartSecondary,
  expansion: COLORS.positive,
  'late-cycle': COLORS.accent,
  downturn: COLORS.negative,
  repair: COLORS.chart6mo,
};

function MacrobotPhases({ c, size = 10 }: { c: GlobalCountry; size?: number }) {
  const m = c.cycle.macrobot;
  if (!m || (!m.corporate && !m.household)) return null;
  const pill = (tag: string, p: MacrobotPhase | null) => (
    <span style={{ color: p ? MACRO_PHASE_COLOR[p] : 'var(--text-dim)', marginRight: 8 }}>
      <span className="dim">{tag}</span> {p ?? '—'}
    </span>
  );
  return <span className="mono" style={{ fontSize: size, whiteSpace: 'nowrap' }}>{pill('C', m.corporate)}{pill('H', m.household)}</span>;
}

const quarterLabel = (iso: string) => {
  const m = Number(iso.slice(5, 7));
  return `${iso.slice(0, 4)}Q${Math.floor((m - 1) / 3) + 1}`;
};

function fmtNum(v: number | null | undefined, digits = 1): string {
  if (v == null || Number.isNaN(v)) return '—';
  return v.toFixed(digits);
}

function signed(v: number | null | undefined, digits = 1): string {
  if (v == null) return '—';
  return `${v > 0 ? '+' : ''}${v.toFixed(digits)}`;
}

/** Cool blue below the 50th percentile, hot red above; intensity = distance. */
function heatBg(heat: number | null): string {
  if (heat == null) return 'transparent';
  const d = (heat - 50) / 50;
  return d >= 0
    ? `rgba(255, 59, 59, ${(0.08 + 0.5 * d).toFixed(3)})`
    : `rgba(74, 144, 217, ${(0.08 + 0.4 * -d).toFixed(3)})`;
}

function compositeColor(v: number | null): string {
  if (v == null) return 'var(--text-dim)';
  return v >= 70 ? 'var(--negative)' : v >= 55 ? 'var(--warning)' : 'var(--text-primary)';
}

function cellTitle(country: GlobalCountry, m: GlobalMetric, c: GlobalCell, since: string): string {
  const lines = [
    `${country.name} — ${m.label}`,
    `${fmtNum(c.value, 2)} ${m.unit} (${m.freq === 'Q' ? quarterLabel(c.date) : c.date.slice(0, 7)})`,
    `1y change: ${signed(c.chg_1y, 2)}`,
    c.pctl != null
      ? `Percentile since ${since.slice(0, 4)}: ${c.pctl.toFixed(0)} (n=${c.n_obs})` +
        (m.orientation < 0 ? ' — lower is hotter' : '')
      : 'Too little history for a percentile',
  ];
  if (c.stale) lines.push('STALE — source has not updated recently');
  lines.push('', m.help);
  return lines.join('\n');
}

// ── Heatmap ─────────────────────────────────────────────────────────────────
export interface HeatmapGroup {
  key: GlobalMetricGroup;
  title: string;      // column-group banner
  composite: string;  // composite column header
}

export function GlobalHeatmap({
  data,
  countries,
  selected,
  onSelect,
  title,
  groups,
  showPhase = false,
  footnote,
  minCells = 1,
}: {
  data: GlobalOverview;
  countries: GlobalCountry[];
  selected: string;
  onSelect: (code: string) => void;
  title: string;
  groups: HeatmapGroup[];
  showPhase?: boolean;
  footnote: string;
  /** Countries with fewer measures than this in the panel are listed below the table, not as rows. */
  minCells?: number;
}) {
  const heatMetrics = groups.flatMap((g) => data.metrics.filter((m) => m.heat && m.group === g.key));
  const starts = new Set<number>();
  let offset = 0;
  for (const g of groups) {
    starts.add(offset);
    offset += data.metrics.filter((m) => m.heat && m.group === g.key).length;
  }
  // Only countries with at least one cell in this panel's measures.
  const nCells = (c: GlobalCountry) => heatMetrics.filter((m) => c.cells[m.key]).length;
  const rows = countries.filter((c) => nCells(c) >= minCells);
  const thin = countries.filter((c) => nCells(c) > 0 && nCells(c) < minCells);
  const regions = [...new Set(rows.map((c) => c.region))];
  const groupStart = { borderLeft: '1px solid var(--border-bright)' };
  const fixedCols = 1 + (showPhase ? 1 : 0) + groups.length;

  return (
    <Panel
      title={title}
      subtitle={`EACH CELL = PERCENTILE IN THAT COUNTRY'S OWN HISTORY SINCE ${data.pctl_since.slice(0, 4)} · RED = HOT · BLUE = COOL · ARROW = 1Y DIRECTION · HOVER FOR DETAIL`}
    >
      <div style={{ overflowX: 'auto' }}>
        <table className="data-table" style={{ minWidth: 900 }}>
          <thead>
            <tr>
              <th rowSpan={2}>COUNTRY</th>
              {showPhase && <th rowSpan={2} title="macrobot cycle phase, C = corporate, H = household (stress-aware). Italic = credit-gap quadrant where macrobot has no coverage.">CYCLE PHASE · C / H</th>}
              {groups.map((g) => (
                <th key={g.key} rowSpan={2} style={{ textAlign: 'right' }} title={`Average heat of the ${g.composite.toLowerCase()} measures (needs 2+ live cells)`}>
                  {g.composite}
                </th>
              ))}
              {groups.map((g) => (
                <th
                  key={g.key}
                  colSpan={data.metrics.filter((m) => m.heat && m.group === g.key).length}
                  style={{ ...groupStart, textAlign: 'center' }}
                >
                  {g.title}
                </th>
              ))}
            </tr>
            <tr>
              {heatMetrics.map((m, i) => (
                <th
                  key={m.key}
                  title={`${m.label} (${m.unit})\n${m.help}`}
                  style={{ textAlign: 'right', whiteSpace: 'nowrap', ...(starts.has(i) ? groupStart : {}) }}
                >
                  {m.short}
                  <div style={{ fontSize: 9, color: 'var(--text-dim)', letterSpacing: 0 }}>{m.unit}</div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {regions.map((region) => (
              <Fragment key={region}>
                <tr>
                  <td
                    colSpan={fixedCols + heatMetrics.length}
                    className="mono"
                    style={{
                      fontSize: 10,
                      color: REGION_COLOR[region] ?? 'var(--text-secondary)',
                      letterSpacing: '0.08em',
                      paddingTop: 10,
                    }}
                  >
                    {region.toUpperCase()}
                  </td>
                </tr>
                {rows
                  .filter((c) => c.region === region)
                  .map((c) => {
                    const phase = c.cycle.phase ? PHASE_META[c.cycle.phase] : null;
                    const isSel = c.code === selected;
                    return (
                      <tr
                        key={c.code}
                        onClick={() => onSelect(c.code)}
                        style={{
                          cursor: 'pointer',
                          background: isSel ? 'rgba(255, 153, 0, 0.08)' : undefined,
                          outline: isSel ? '1px solid var(--text-accent)' : undefined,
                        }}
                      >
                        <td style={{ whiteSpace: 'nowrap' }}>
                          <span className="mono dim" style={{ fontSize: 10, marginRight: 6 }}>{c.code}</span>
                          {c.name}
                        </td>
                        {showPhase && (
                          <td
                            className="mono"
                            style={{ fontSize: 10, whiteSpace: 'nowrap' }}
                            title={[
                              c.cycle.macrobot?.note ? `macrobot: ${c.cycle.macrobot.note}` : 'macrobot does not cover this economy',
                              phase ? `Credit-gap quadrant: ${phase.blurb} (gap ${fmtNum(c.cycle.gap)}pp, ${signed(c.cycle.gap_chg_4q)}pp over 4Q, ${c.cycle.date ? quarterLabel(c.cycle.date) : ''})` : 'No credit-gap data',
                            ].join('\n')}
                          >
                            {c.cycle.macrobot?.corporate || c.cycle.macrobot?.household ? (
                              <MacrobotPhases c={c} />
                            ) : (
                              <span style={{ color: phase?.color ?? 'var(--text-dim)', fontStyle: 'italic' }}>
                                {phase ? `gap ${phase.label}` : '—'}
                              </span>
                            )}
                          </td>
                        )}
                        {groups.map((g) => {
                          const v = c[g.key as 'buildup' | 'pressure' | 'conditions' | 'quality'] ?? null;
                          return (
                            <td key={g.key} className="mono" style={{ textAlign: 'right', color: compositeColor(v), fontWeight: 700 }}>
                              {fmtNum(v, 0)}
                            </td>
                          );
                        })}
                        {heatMetrics.map((m, i) => {
                          const cell = c.cells[m.key];
                          const border = starts.has(i) ? groupStart : {};
                          if (!cell) {
                            return (
                              <td key={m.key} className="mono dim" style={{ textAlign: 'right', ...border }}>—</td>
                            );
                          }
                          const arrow = cell.chg_1y == null || Math.abs(cell.chg_1y) < 1e-9
                            ? ''
                            : cell.chg_1y > 0 ? '▲' : '▼';
                          return (
                            <td
                              key={m.key}
                              className="mono"
                              title={cellTitle(c, m, cell, data.pctl_since)}
                              style={{
                                textAlign: 'right',
                                background: cell.stale ? 'transparent' : heatBg(cell.heat),
                                color: cell.stale ? 'var(--text-dim)' : 'var(--text-primary)',
                                fontStyle: cell.stale ? 'italic' : undefined,
                                whiteSpace: 'nowrap',
                                ...border,
                              }}
                            >
                              {fmtNum(cell.value, m.decimals ?? 1)}
                              <span style={{ fontSize: 8, marginLeft: 3, color: 'var(--text-secondary)' }}>{arrow}</span>
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      {thin.length > 0 && (
        <div className="mono" style={{ fontSize: 10, marginTop: 6, color: 'var(--text-secondary)' }}>
          Thin coverage (fewer than {minCells} measures here):{' '}
          {thin.map((c, i) => (
            <span key={c.code}>
              {i > 0 && ' · '}
              <button type="button" onClick={() => onSelect(c.code)}
                style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer', font: 'inherit',
                  color: c.code === selected ? 'var(--text-accent)' : 'var(--text-primary)' }}>
                {c.name}
              </button>
              <span className="dim"> ({nCells(c)})</span>
            </span>
          ))}
        </div>
      )}
      <div className="mono dim" style={{ fontSize: 10, marginTop: 8, lineHeight: 1.5 }}>{footnote}</div>
    </Panel>
  );
}

// ── Cycle clock ─────────────────────────────────────────────────────────────
interface ClockPoint {
  code: string;
  name: string;
  region: string;
  x: number;
  y: number;
  date: string | null;
  /** Draw the code label (false when it would sit on top of another label). */
  label?: boolean;
}

interface TrailPoint {
  x: number;
  y: number;
  date: string;
  age: number;          // 0 = oldest … 1 = latest
  yearStart: boolean;   // first quarter of a calendar year (labelled)
}

const TRAIL_OPTIONS = ['3Y', '5Y', '10Y', 'ALL'] as const;
type TrailRange = (typeof TRAIL_OPTIONS)[number];

/** The selected country's path through the clock: (gap, 4-quarter change) each quarter. */
function trailFor(country: GlobalCountry | undefined, range: TrailRange): TrailPoint[] {
  const hist = country?.history?.CREDIT_GAP ?? [];
  if (hist.length < 6) return [];
  const pts: { x: number; y: number; date: string }[] = [];
  for (let i = 4; i < hist.length; i++) {
    const [d, v] = hist[i];
    const [d4, v4] = hist[i - 4];
    // Only a true 4-quarter change: skip if the series has a hole in between.
    const months = (Number(d.slice(0, 4)) - Number(d4.slice(0, 4))) * 12 + Number(d.slice(5, 7)) - Number(d4.slice(5, 7));
    if (months !== 12) continue;
    pts.push({ x: v, y: v - v4, date: d });
  }
  if (!pts.length) return [];
  const years = range === 'ALL' ? Infinity : Number(range.replace('Y', ''));
  const last = pts[pts.length - 1].date;
  const cutoff = `${Number(last.slice(0, 4)) - years}${last.slice(4)}`;
  const kept = range === 'ALL' ? pts : pts.filter((p) => p.date > cutoff);
  return kept.map((p, i) => ({
    ...p,
    age: kept.length > 1 ? i / (kept.length - 1) : 1,
    yearStart: i === 0 || p.date.slice(0, 4) !== kept[i - 1].date.slice(0, 4),
  }));
}

function TrailDot(props: { cx?: number; cy?: number; payload?: TrailPoint; stride: number }) {
  const { cx, cy, payload, stride } = props;
  if (cx == null || cy == null || !payload) return null;
  const year = Number(payload.date.slice(0, 4));
  const label = payload.yearStart && (payload.age === 0 || year % stride === 0);
  return (
    <g>
      <circle cx={cx} cy={cy} r={2.5} fill={COLORS.accent} fillOpacity={0.25 + 0.75 * payload.age} />
      {label && (
        <text x={cx + 5} y={cy - 5} fontSize={9} fill={COLORS.textSecondary} fontFamily="monospace">{year}</text>
      )}
    </g>
  );
}

function ClockDot(props: {
  cx?: number;
  cy?: number;
  payload?: ClockPoint;
  selected: string;
  onSelect: (code: string) => void;
  dimOthers?: boolean;
}) {
  const { cx, cy, payload, selected, onSelect, dimOthers } = props;
  if (cx == null || cy == null || !payload) return null;
  const color = REGION_COLOR[payload.region] ?? COLORS.textSecondary;
  const isSel = payload.code === selected;
  return (
    <g style={{ cursor: 'pointer' }} opacity={dimOthers && !isSel ? 0.3 : 1} onClick={() => onSelect(payload.code)}>
      <circle cx={cx} cy={cy} r={isSel ? 6 : 4} fill={color} stroke={isSel ? COLORS.textPrimary : 'none'} strokeWidth={1.5} />
      <title>{payload.name}</title>
      {(payload.label !== false || isSel) && (
        <text x={cx + 7} y={cy + 3} fontSize={10} fill={isSel ? COLORS.textPrimary : COLORS.textSecondary} fontFamily="monospace">
          {payload.code}
        </text>
      )}
    </g>
  );
}

export function CycleClock({
  countries,
  selected,
  onSelect,
}: {
  countries: GlobalCountry[];
  selected: string;
  onSelect: (code: string) => void;
}) {
  const [range, setRange] = useState<TrailRange>('5Y');
  const [showTrail, setShowTrail] = useState(true);
  const selCountry = countries.find((c) => c.code === selected);
  const trail = showTrail ? trailFor(selCountry, range) : [];
  const stride = range === 'ALL' ? 5 : range === '10Y' ? 2 : 1;
  const points: ClockPoint[] = countries
    .filter((c) => c.cycle.gap != null && c.cycle.gap_chg_4q != null)
    .map((c) => ({
      code: c.code,
      name: c.name,
      region: c.region,
      x: c.cycle.gap as number,
      y: c.cycle.gap_chg_4q as number,
      date: c.cycle.date,
    }));
  // Symmetric domains rounded to a clean step so 0 sits mid-axis on a tick.
  const niceAxis = (raw: number) => {
    const step = raw > 40 ? 20 : raw > 20 ? 10 : raw > 8 ? 5 : 2;
    const max = Math.ceil(raw / step) * step;
    const ticks: number[] = [];
    for (let t = -max; t <= max; t += step) ticks.push(t);
    return { max, ticks };
  };
  const xAxis = niceAxis(Math.max(10, ...points.map((p) => Math.abs(p.x)), ...trail.map((p) => Math.abs(p.x))) * 1.1);
  const yAxis = niceAxis(Math.max(2, ...points.map((p) => Math.abs(p.y)), ...trail.map((p) => Math.abs(p.y))) * 1.1);
  const maxX = xAxis.max;
  const maxY = yAxis.max;
  // Label collisions: the selected country first, then outliers inward; a label is dropped when an
  // already-labelled point sits within ~4% of the x range and ~5% of the y range (hover shows the name).
  {
    const order = [...points].sort((a, b) =>
      (b.code === selected ? 1 : 0) - (a.code === selected ? 1 : 0)
      || Math.hypot(b.x / maxX, b.y / maxY) - Math.hypot(a.x / maxX, a.y / maxY));
    const placed: ClockPoint[] = [];
    for (const p of order) {
      p.label = !placed.some((q) => Math.abs(q.x - p.x) < 0.08 * maxX && Math.abs(q.y - p.y) < 0.1 * maxY);
      if (p.label) placed.push(p);
    }
  }
  // Quadrant labels, pinned inside the plot corners (left side clears the axis).
  // Plain-English name on the line nearest the corner's edge, technical tag on the other.
  const corner = (right: boolean, y: number, phase: GlobalPhase, bottom = false) => {
    const common = { x: right ? '100%' : 40, dx: right ? -28 : 0, fontFamily: 'monospace', textAnchor: right ? 'end' : 'start', letterSpacing: '0.06em' } as const;
    const [tY, lY] = bottom ? [y - 11, y] : [y, y + 11];
    return (
      <g>
        <text {...common} y={tY} fontSize={10} fill={PHASE_META[phase].color}>{PHASE_META[phase].title}</text>
        <text {...common} y={lY} fontSize={8} fill={COLORS.textDim}>{PHASE_META[phase].label}</text>
      </g>
    );
  };

  return (
    <Panel
      title="Credit-Gap Clock"
      subtitle="X = CREDIT GAP (PP) · Y = 4Q CHANGE · BIS · BUILD-UP ONLY (PHASE WITH STRESS: HEATMAP)"
      actions={(
        <span style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
          <span className="mono dim" style={{ fontSize: 10, whiteSpace: 'nowrap' }}>{selCountry?.code ?? ''} PATH</span>
          <RangeToggle options={TRAIL_OPTIONS} value={range} onChange={(v) => { setRange(v); setShowTrail(true); }} />
          <button type="button" className="btn" onClick={() => setShowTrail(!showTrail)}
            style={{ padding: '2px 6px', fontSize: 10, color: showTrail ? 'var(--text-secondary)' : 'var(--text-accent)' }}>
            {showTrail ? 'HIDE' : 'SHOW'}
          </button>
        </span>
      )}
    >
      <div style={{ height: 320, position: 'relative' }}>
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 16, right: 24, bottom: 8, left: 0 }}>
            <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
            <ReferenceArea x1={0} x2={maxX} y1={0} y2={maxY} fill={COLORS.negative} fillOpacity={0.05} />
            <ReferenceArea x1={-maxX} x2={0} y1={-maxY} y2={0} fill={COLORS.neutral} fillOpacity={0.05} />
            <XAxis
              type="number"
              dataKey="x"
              domain={[-maxX, maxX]}
              ticks={xAxis.ticks}
              tickFormatter={(v: number) => v.toFixed(0)}
              stroke={COLORS.textDim}
              tick={{ fontSize: 10, fill: COLORS.textSecondary }}
            />
            <YAxis
              type="number"
              dataKey="y"
              domain={[-maxY, maxY]}
              ticks={yAxis.ticks}
              tickFormatter={(v: number) => v.toFixed(0)}
              stroke={COLORS.textDim}
              tick={{ fontSize: 10, fill: COLORS.textSecondary }}
              width={32}
            />
            <ZAxis range={[40, 40]} />
            <ReferenceLine x={0} stroke={COLORS.borderBright} />
            <ReferenceLine y={0} stroke={COLORS.borderBright} />
            <Tooltip
              cursor={false}
              content={({ active, payload }) => {
                const raw = active ? payload?.[0]?.payload : undefined;
                if (!raw) return null;
                if ('age' in raw) {
                  const t = raw as TrailPoint;
                  return (
                    <TooltipShell title={`${selCountry?.name ?? ''} · ${quarterLabel(t.date)}`}>
                      <div>Gap: {signed(t.x)}pp</div>
                      <div>4Q change: {signed(t.y)}pp</div>
                    </TooltipShell>
                  );
                }
                const p = raw as ClockPoint;
                return (
                  <TooltipShell title={`${p.name}${p.date ? ` · ${quarterLabel(p.date)}` : ''}`}>
                    <div>Gap: {signed(p.x)}pp</div>
                    <div>4Q change: {signed(p.y)}pp</div>
                  </TooltipShell>
                );
              }}
            />
            {trail.length > 1 && (
              <Scatter
                data={trail}
                line={{ stroke: COLORS.accent, strokeOpacity: 0.55, strokeWidth: 1.25 }}
                shape={(props: unknown) => <TrailDot {...(props as object)} stride={stride} />}
                isAnimationActive={false}
              />
            )}
            <Scatter
              data={points}
              shape={(props: unknown) => (
                <ClockDot {...(props as object)} selected={selected} onSelect={onSelect} dimOthers={trail.length > 1} />
              )}
              isAnimationActive={false}
            />
          </ScatterChart>
        </ResponsiveContainer>
        <svg style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }} width="100%" height="100%">
          {corner(false, 28, 'recovery')}
          {corner(true, 28, 'late')}
          {corner(false, 282, 'deleveraging', true)}
          {corner(true, 282, 'downturn', true)}
        </svg>
      </div>
      <div className="mono dim" style={{ fontSize: 10, marginTop: 4 }}>
        Click a country to draw its path over the chosen window (faded = older; each point is a quarter: gap and its change over the prior year).
        Countries tend to move clockwise: below trend ↑ → above trend ↑ → above trend ↓ → below trend ↓.
        The gap is a slow, early signal (2-5y horizon): pair it with debt service and the pressure columns.
      </div>
    </Panel>
  );
}

// ── Regional spreads ────────────────────────────────────────────────────────
export function RegionalSpreads({ data }: { data: GlobalOverview }) {
  const rows = useMemo(() => {
    const byDate = new Map<string, Record<string, number | string>>();
    for (const s of data.spreads) {
      for (const [d, v] of s.history) {
        const row = byDate.get(d) ?? { date: d };
        row[s.id] = v;
        byDate.set(d, row);
      }
    }
    return [...byDate.values()].sort((a, b) => String(a.date).localeCompare(String(b.date)));
  }, [data.spreads]);

  return (
    <Panel title="Regional Credit Spreads" subtitle="ICE BOFA OAS (%) · FRED CARRIES ~3Y OF HISTORY · PCTL = WITHIN THAT 3Y">
      <div style={{ height: 200 }}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={rows} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
            <XAxis
              dataKey="date"
              tickFormatter={(v: string) => v.slice(0, 7)}
              stroke={COLORS.textDim}
              tick={{ fontSize: 10, fill: COLORS.textSecondary }}
              minTickGap={40}
            />
            <YAxis
              stroke={COLORS.textDim}
              tick={{ fontSize: 10, fill: COLORS.textSecondary }}
              width={32}
              domain={['auto', 'auto']}
            />
            <Tooltip
              content={({ active, payload, label }) => {
                if (!active || !payload?.length) return null;
                return (
                  <TooltipShell title={fmtDate(String(label))}>
                    {payload.map((p) => (
                      <div key={String(p.dataKey)} style={{ color: p.color }}>
                        {p.name}: {typeof p.value === 'number' ? p.value.toFixed(2) : '—'}
                      </div>
                    ))}
                  </TooltipShell>
                );
              }}
            />
            {data.spreads.map((s) => (
              <Line
                key={s.id}
                dataKey={s.id}
                name={s.label}
                stroke={REGION_COLOR[s.region] ?? COLORS.textSecondary}
                dot={false}
                strokeWidth={1.4}
                connectNulls
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <table className="data-table" style={{ marginTop: 6 }}>
        <thead>
          <tr>
            <th>INDEX</th>
            <th style={{ textAlign: 'right' }}>OAS</th>
            <th style={{ textAlign: 'right' }}>3M Δ</th>
            <th style={{ textAlign: 'right' }}>1Y Δ</th>
            <th style={{ textAlign: 'right' }}>3Y PCTL</th>
          </tr>
        </thead>
        <tbody>
          {data.spreads.map((s) => (
            <tr key={s.id}>
              <td>
                <span style={{ color: REGION_COLOR[s.region], marginRight: 6 }}>●</span>
                {s.label}
              </td>
              <td className="mono" style={{ textAlign: 'right' }}>{s.value.toFixed(2)}</td>
              <td className="mono" style={{ textAlign: 'right' }}>{signed(s.chg_3m == null ? null : s.chg_3m * 100, 0)}bp</td>
              <td className="mono" style={{ textAlign: 'right' }}>{signed(s.chg_1y == null ? null : s.chg_1y * 100, 0)}bp</td>
              <td className="mono" style={{ textAlign: 'right' }}>{fmtNum(s.pctl_3y, 0)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

// ── Country detail ──────────────────────────────────────────────────────────
function MiniChart({ metric, points, cell }: {
  metric: GlobalMetric;
  points: [string, number][];
  cell: GlobalCell | undefined;
}) {
  const rows = points.map(([date, value]) => ({ date, value }));
  const crossesZero = points.some(([, v]) => v < 0) && points.some(([, v]) => v > 0);
  return (
    <div style={{ border: '1px solid var(--border)', padding: '6px 8px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'baseline' }}>
        <span style={{ fontSize: 11 }} title={metric.help}>{metric.label}</span>
        <span className="mono" style={{ fontSize: 11, color: cell?.stale ? 'var(--text-dim)' : 'var(--text-primary)' }}>
          {fmtNum(cell?.value, Math.max(2, metric.decimals ?? 1))}
          <span className="dim" style={{ fontSize: 9, marginLeft: 3 }}>{metric.unit}</span>
        </span>
      </div>
      <div className="mono dim" style={{ fontSize: 9, display: 'flex', justifyContent: 'space-between' }}>
        <span>{cell ? (metric.freq === 'Q' ? quarterLabel(cell.date) : cell.date.slice(0, 7)) : ''}{cell?.stale ? ' · STALE' : ''}</span>
        <span>{cell?.pctl != null ? `PCTL ${cell.pctl.toFixed(0)}` : ''}</span>
      </div>
      <div style={{ height: 80 }}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={rows} margin={{ top: 4, right: 2, bottom: 0, left: 2 }}>
            <XAxis dataKey="date" hide />
            <YAxis hide domain={['auto', 'auto']} />
            {crossesZero && <ReferenceLine y={0} stroke={COLORS.borderBright} />}
            <Tooltip
              content={({ active, payload, label }) => {
                if (!active || !payload?.length) return null;
                const v = payload[0].value;
                return (
                  <TooltipShell title={quarterLabel(String(label))}>
                    <div>{typeof v === 'number' ? v.toFixed(2) : '—'} {metric.unit}</div>
                  </TooltipShell>
                );
              }}
            />
            <Line
              dataKey="value"
              stroke={metric.group === 'pressure' ? COLORS.chartSecondary : metric.group === 'buildup' ? COLORS.accent : COLORS.textSecondary}
              dot={false}
              strokeWidth={1.3}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function CountryDetail({ data, country }: { data: GlobalOverview; country: GlobalCountry }) {
  const metrics = data.metrics.filter((m) => (country.history[m.key]?.length ?? 0) > 1);
  const phase = country.cycle.phase ? PHASE_META[country.cycle.phase] : null;
  return (
    <Panel
      title={`${country.name} — Credit Cycle Detail`}
      subtitle="QUARTERLY SINCE 2000 · ORANGE = BUILD-UP · BLUE = PRESSURE · GREY = CONTEXT"
      actions={(
        <span style={{ display: 'flex', gap: 10, alignItems: 'baseline' }}>
          <MacrobotPhases c={country} size={11} />
          {phase && <span className="mono dim" style={{ fontSize: 10, color: phase.color }}>gap {phase.label}</span>}
        </span>
      )}
    >
      {metrics.length === 0 ? (
        <div className="mono dim" style={{ fontSize: 11 }}>No history for {country.name} yet.</div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(210px, 1fr))', gap: 8 }}>
          {metrics.map((m) => (
            <MiniChart key={m.key} metric={m} points={country.history[m.key]} cell={country.cells[m.key]} />
          ))}
        </div>
      )}
    </Panel>
  );
}

// ── Securitisation / ABF activity ──────────────────────────────────────────
const SEC_COLORS = [COLORS.accent, COLORS.chartSecondary, COLORS.chartTertiary, COLORS.chart6mo, '#f4978e', '#5b8ff9'];

function mergeHistory(items: GlobalSecuritisation[]) {
  const byDate = new Map<string, Record<string, number | string>>();
  for (const s of items) {
    for (const [d, v] of s.history) {
      const row = byDate.get(d) ?? { date: d };
      row[s.id] = v;
      byDate.set(d, row);
    }
  }
  return [...byDate.values()].sort((a, b) => String(a.date).localeCompare(String(b.date)));
}

function SecTooltip({ active, payload, label, unit }: {
  active?: boolean;
  payload?: { name?: string; value?: number; color?: string }[];
  label?: string;
  unit: string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <TooltipShell title={quarterLabel(String(label))}>
      {payload.map((p) => (
        <div key={p.name} style={{ color: p.color }}>
          {p.name}: {p.value != null ? `${p.value.toFixed(1)} ${unit}` : '—'}
        </div>
      ))}
    </TooltipShell>
  );
}

export function SecuritisationPanel({ data }: { data: GlobalOverview }) {
  const items = useMemo(() => data.securitisation ?? [], [data.securitisation]);
  const pick = (kind: string) => items.filter((s) => s.kind === kind);
  const stocks = useMemo(() => items.filter((s) => s.kind === 'stock'), [items]);
  const flows = useMemo(() => items.filter((s) => s.kind === 'flow'), [items]);
  const collateral = useMemo(() => items.filter((s) => s.kind === 'collateral'), [items]);
  const total = useMemo(() => items.filter((s) => s.kind === 'issuance'), [items]);
  const stockRows = useMemo(() => mergeHistory(stocks), [stocks]);
  const flowRows = useMemo(() => mergeHistory(flows).slice(-24), [flows]);
  const collRows = useMemo(() => mergeHistory(collateral).slice(-12), [collateral]);
  const totalRows = useMemo(() => mergeHistory(total), [total]);
  if (items.length === 0) return null;
  const usByTag = new Map(pick('collateral_us').map((s) => [s.id.split('_').pop(), s]));
  const short = (label: string) =>
    label.replace(/^(Euro area|Europe|US) — /, '').replace(/\s*\(.*\)$/, '');
  const axis = { stroke: COLORS.textDim, tick: { fontSize: 10, fill: COLORS.textSecondary } };
  const label = (t: string) => (
    <div className="mono dim" style={{ fontSize: 10, marginBottom: 4 }}>{t}</div>
  );

  return (
    <Panel
      title="Securitisation Activity — Europe"
      subtitle="NEW ISSUANCE (AFME QUARTERLY DATA REPORT) · LOANS HELD BY EURO-AREA SECURITISATION VEHICLES (ECB FVC)"
    >
      <div className="grid-2">
        {collateral.length > 0 && (
          <div>
            {label(`EUROPEAN ISSUANCE BY COLLATERAL (${collateral[0].unit}) · LAST 12 QUARTERS`)}
            <div style={{ height: 190 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={collRows} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                  <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
                  <XAxis dataKey="date" tickFormatter={quarterLabel} minTickGap={20} {...axis} />
                  <YAxis width={40} {...axis} />
                  <Tooltip content={<SecTooltip unit={collateral[0].unit} />} cursor={{ fill: 'rgba(255,255,255,0.04)' }} />
                  <Legend wrapperStyle={{ fontSize: 10 }} />
                  {collateral.map((s, i) => (
                    <Bar key={s.id} dataKey={s.id} name={short(s.label)} stackId="c"
                         fill={SEC_COLORS[i % SEC_COLORS.length]} isAnimationActive={false} />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}
        {collateral.length > 0 && (
          <div>
            {label(`LATEST QUARTER (${quarterLabel(collateral[0].date)}) · EUROPE VS US · ${collateral[0].unit}`)}
            <table className="data-table">
              <thead>
                <tr>
                  <th>COLLATERAL</th>
                  <th style={{ textAlign: 'right' }}>EUROPE</th>
                  <th style={{ textAlign: 'right' }}>1Y Δ</th>
                  <th style={{ textAlign: 'right' }}>US</th>
                  <th style={{ textAlign: 'right' }}>1Y Δ</th>
                </tr>
              </thead>
              <tbody>
                {collateral.map((s) => {
                  const us = usByTag.get(s.id.split('_').pop());
                  return (
                    <tr key={s.id}>
                      <td>{short(s.label)}</td>
                      <td className="mono" style={{ textAlign: 'right' }}>{s.value.toFixed(1)}</td>
                      <td className="mono" style={{ textAlign: 'right' }}>{signed(s.chg_1y)}</td>
                      <td className="mono" style={{ textAlign: 'right' }}>{us ? us.value.toFixed(1) : '—'}</td>
                      <td className="mono" style={{ textAlign: 'right' }}>{us ? signed(us.chg_1y) : '—'}</td>
                    </tr>
                  );
                })}
                {total[0] && (
                  <tr>
                    <td style={{ fontWeight: 700 }}>Total (all types)</td>
                    <td className="mono" style={{ textAlign: 'right', fontWeight: 700 }}>{total[0].value.toFixed(1)}</td>
                    <td className="mono" style={{ textAlign: 'right' }}>{signed(total[0].chg_1y)}</td>
                    <td />
                    <td />
                  </tr>
                )}
              </tbody>
            </table>
            <div className="mono dim" style={{ fontSize: 10, marginTop: 6 }}>
              AFME reports US issuance in € too. Europe ABS = auto, cards, consumer, leases; US excludes agency MBS.
            </div>
          </div>
        )}
        {totalRows.length > 0 && (
          <div>
            {label(`TOTAL EUROPEAN ISSUANCE SINCE 2010 (${total[0].unit})`)}
            <div style={{ height: 170 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={totalRows} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                  <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
                  <XAxis dataKey="date" ticks={yearTicks(totalRows.map((r) => String(r.date)))} interval={0} tickFormatter={(v: string) => v.slice(0, 4)} {...axis} />
                  <YAxis width={40} {...axis} />
                  <Tooltip content={<SecTooltip unit={total[0].unit} />} cursor={{ fill: 'rgba(255,255,255,0.04)' }} />
                  {total.map((s) => (
                    <Bar key={s.id} dataKey={s.id} name="Total issuance" fill={COLORS.accent} isAnimationActive={false} />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}
        {stocks.length > 0 && (
          <div>
            {label(`EURO-AREA SECURITISED LOANS OUTSTANDING (${stocks[0].unit}) · NET NEW (${flows[0]?.unit ?? ''}) LAST 6Y`)}
            <div style={{ height: 85 }}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={stockRows} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                  <XAxis dataKey="date" hide />
                  <YAxis width={40} domain={['auto', 'auto']} {...axis} />
                  <Tooltip content={<SecTooltip unit={stocks[0].unit} />} />
                  {stocks.map((s, i) => (
                    <Line key={s.id} dataKey={s.id} name={short(s.label)} stroke={SEC_COLORS[i % SEC_COLORS.length]}
                          dot={false} strokeWidth={1.4} connectNulls isAnimationActive={false} />
                  ))}
                </LineChart>
              </ResponsiveContainer>
            </div>
            <div style={{ height: 85 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={flowRows} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                  <XAxis dataKey="date" tickFormatter={quarterLabel} minTickGap={30} {...axis} />
                  <YAxis width={40} {...axis} />
                  <ReferenceLine y={0} stroke={COLORS.borderBright} />
                  <Tooltip content={<SecTooltip unit={flows[0]?.unit ?? ''} />} cursor={{ fill: 'rgba(255,255,255,0.04)' }} />
                  {flows.map((s, i) => (
                    <Bar key={s.id} dataKey={s.id} name={short(s.label)} fill={SEC_COLORS[i % SEC_COLORS.length]} isAnimationActive={false} />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="mono dim" style={{ fontSize: 10 }}>
              Orange = household loans, blue = corporate. Net flows = new securitisations minus amortisation, so they go
              negative when issuance lags run-off.
            </div>
          </div>
        )}
      </div>
    </Panel>
  );
}
