// Spending split — discretionary vs essential real consumption and how each
// responds to job loss and a real-wage squeeze (macrobot's `consumer_spending`:
// BEA personal consumption by type of product, 15 categories, 1966+).

import { yearTicks } from '../../lib/utils';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { COLORS } from '../../lib/colors';
import type { MacroViews } from '../../lib/types';
import Panel from '../shared/Panel';
import TooltipShell from '../charts/TooltipShell';
import DocLink from './DocLink';
import { stressSpending, type HouseholdScenario } from '../../lib/householdScenario';

type Group = 'discretionary' | 'essential' | 'mixed';
export interface SpendingSensitivity {
  key: string; label: string; group: Group; is_group: boolean;
  beta_u: number; t_u: number; beta_rw: number; t_rw: number; r2: number; n: number;
}
export interface SpendingStress { key: string; label: string; group: Group; is_group: boolean; change_pct: number }
export interface SpendingEpisode { episode: string; start: string; end: string; discretionary: number; essential: number; mixed: number }
export interface ConsumerSpending {
  sensitivities: SpendingSensitivity[];
  stress: SpendingStress[];
  episodes: SpendingEpisode[];
  essential_share: { date: string; value: number }[];
  units: string;
}

const GROUP_COLOR: Record<Group, string> = {
  discretionary: COLORS.accent,
  essential: COLORS.chartSecondary,
  mixed: COLORS.textSecondary,
};
const head = (t: string) => (
  <div className="muted" style={{ fontSize: 9, letterSpacing: '0.12em', textTransform: 'uppercase', marginBottom: 4 }}>{t}</div>
);
const signed = (x: number, dp = 1, unit = '') => `${x >= 0 ? '+' : ''}${x.toFixed(dp)}${unit}`;
const axisTick = { fill: COLORS.textSecondary, fontSize: 10 };

function GroupTile({ s, stress }: { s: SpendingSensitivity; stress?: SpendingStress }) {
  return (
    <div style={{ border: `1px solid ${COLORS.border}`, borderLeft: `3px solid ${GROUP_COLOR[s.group]}`, padding: '8px 12px', background: COLORS.bgPanel }}>
      {head(`${s.label} spending`)}
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
        <span style={{ fontSize: 22, fontWeight: 700, color: GROUP_COLOR[s.group] }}>{signed(s.beta_u, 1, '%')}</span>
        <span className="muted" style={{ fontSize: 10 }}>per +1pp unemployment (t {s.t_u.toFixed(1)})</span>
      </div>
      <div className="muted" style={{ fontSize: 10 }}>
        {signed(s.beta_rw, 1, '%')} per +1% real wages (t {s.t_rw.toFixed(1)})
        {stress && <> · stress {signed(stress.change_pct, 1, '%')}</>}
      </div>
    </div>
  );
}

export default function SpendingSplitPanel({ views, scenario }: { views: MacroViews; scenario?: HouseholdScenario }) {
  const cs = views.consumer_spending;
  const meth = views.methodology?.consumer_spending;
  if (!cs || !cs.sensitivities.length) {
    return (
      <Panel title="Spending Split">
        <div className="muted" style={{ fontSize: 11 }}>No spending data in this bundle — run macrobot&apos;s consumer_spending model.</div>
      </Panel>
    );
  }
  const groups = cs.sensitivities.filter((s) => s.is_group);
  const stressRows = scenario ? stressSpending(cs.sensitivities, scenario.shock) : cs.stress;
  const stressBy = new Map(stressRows.map((s) => [s.key, s]));
  const cats = cs.sensitivities.filter((s) => !s.is_group).sort((a, b) => a.beta_u - b.beta_u);
  const share = cs.essential_share.map((p) => ({ date: p.date, pct: p.value * 100 }));
  const last = share.at(-1);
  const yearAgo = share.length > 4 ? share.at(-5) : undefined;
  const order: Group[] = ['discretionary', 'essential', 'mixed'];

  return (
    <Panel title="Spending Split" subtitle={<>Discretionary vs essential real spending under job loss and a real-wage squeeze <DocLink m={meth} /></>}>
      <div className="stack">
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 10 }}>
          {order.map((g) => groups.find((s) => s.key === g)).filter(Boolean).map((s) => (
            <GroupTile key={s!.key} s={s!} stress={stressBy.get(s!.key)} />
          ))}
          {last && (
            <div style={{ border: `1px solid ${COLORS.border}`, padding: '8px 12px', background: COLORS.bgPanel }}>
              {head('Essentials share of spending')}
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
                <span style={{ fontSize: 22, fontWeight: 700 }}>{last.pct.toFixed(1)}%</span>
                {yearAgo && <span className="muted" style={{ fontSize: 10 }}>{signed(last.pct - yearAgo.pct, 1, 'pp')} vs a year ago</span>}
              </div>
              <div className="muted" style={{ fontSize: 10 }}>of nominal consumption · a rise = necessities crowding out the rest</div>
            </div>
          )}
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: 14 }}>
          <div>
            {head('Real spending change per +1pp unemployment · by category, % over 4 quarters')}
            <ResponsiveContainer width="100%" height={330}>
              <BarChart data={cats} layout="vertical" margin={{ top: 4, right: 20, bottom: 0, left: 8 }}>
                <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" horizontal={false} />
                <XAxis type="number" tick={axisTick} stroke={COLORS.border} tickFormatter={(v: number) => `${v}%`} />
                <YAxis type="category" dataKey="label" tick={{ ...axisTick, fontSize: 9 }} stroke={COLORS.border} width={170} interval={0} />
                <ReferenceLine x={0} stroke={COLORS.borderBright} />
                <Tooltip cursor={{ fill: COLORS.border }} content={({ active, payload }) => {
                  const s = payload?.[0]?.payload as SpendingSensitivity | undefined;
                  return active && s ? (
                    <TooltipShell title={`${s.label} · ${s.group}`}>
                      <div>{signed(s.beta_u, 2, '%')} per +1pp unemployment (t {s.t_u.toFixed(1)})</div>
                      <div>{signed(s.beta_rw, 2, '%')} per +1% real wages (t {s.t_rw.toFixed(1)})</div>
                    </TooltipShell>
                  ) : null;
                }} />
                <Bar dataKey="beta_u" isAnimationActive={false}>
                  {cats.map((s) => (
                    <Cell key={s.key} fill={GROUP_COLOR[s.group]} fillOpacity={Math.abs(s.t_u) >= 2 ? 1 : 0.35} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
            <div className="muted" style={{ fontSize: 9 }}>
              <span style={{ color: GROUP_COLOR.discretionary }}>■</span> discretionary · <span style={{ color: GROUP_COLOR.essential }}>■</span> essential · <span style={{ color: GROUP_COLOR.mixed }}>■</span> mixed · faded = not significant
            </div>
          </div>

          <div className="stack">
            <div>
              {head('Real spending change in past episodes · %')}
              <ResponsiveContainer width="100%" height={170}>
                <BarChart data={cs.episodes} margin={{ top: 6, right: 12, bottom: 0, left: 0 }}>
                  <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" vertical={false} />
                  <XAxis dataKey="episode" tick={{ ...axisTick, fontSize: 9 }} stroke={COLORS.border} interval={0} />
                  <YAxis tick={axisTick} stroke={COLORS.border} width={34} tickFormatter={(v: number) => `${v}%`} />
                  <ReferenceLine y={0} stroke={COLORS.borderBright} />
                  <Tooltip cursor={{ fill: COLORS.border }} content={({ active, payload, label }) =>
                    active && payload?.length ? (
                      <TooltipShell title={label}>
                        {payload.map((p) => (
                          <div key={String(p.dataKey)} style={{ color: p.color }}>{p.name}: {signed(Number(p.value), 1, '%')}</div>
                        ))}
                      </TooltipShell>
                    ) : null} />
                  <Legend wrapperStyle={{ fontSize: 10 }} />
                  {order.map((g) => (
                    <Bar key={g} dataKey={g} name={g[0].toUpperCase() + g.slice(1)} fill={GROUP_COLOR[g]} isAnimationActive={false} />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div>
              {head('Essentials share of nominal spending · last 10 years')}
              <ResponsiveContainer width="100%" height={130}>
                <LineChart data={share} margin={{ top: 6, right: 12, bottom: 0, left: 0 }}>
                  <CartesianGrid stroke={COLORS.border} strokeDasharray="2 4" />
                  <XAxis dataKey="date" tick={axisTick} stroke={COLORS.border} ticks={yearTicks(share.map((r) => r.date))} interval={0} tickFormatter={(d: string) => d.slice(0, 4)} />
                  <YAxis tick={axisTick} stroke={COLORS.border} width={40} domain={['auto', 'auto']} tickFormatter={(v: number) => `${v.toFixed(0)}%`} />
                  <Tooltip content={({ active, payload, label }) =>
                    active && payload?.length ? (
                      <TooltipShell title={label}>{Number(payload[0].value).toFixed(1)}%</TooltipShell>
                    ) : null} />
                  <Line dataKey="pct" stroke={GROUP_COLOR.essential} dot={false} strokeWidth={1.6} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>

        <div className="muted" style={{ fontSize: 10, border: `1px solid ${COLORS.border}`, padding: '6px 10px', background: COLORS.bgPanel, lineHeight: 1.5 }}>
          BEA real consumption, 15 categories, 4-quarter growth vs unemployment and real wages (hourly earnings / CPI), 1966-2026 with 2020-21 left out.
          In 2022-23 real wages fell yet discretionary spending still grew: jobs were strong and pandemic savings cushioned it. A squeeze that arrives with job losses would hit harder.
          Bureau data cannot split purchases by category; this is the aggregate view.
        </div>
      </div>
    </Panel>
  );
}
