// Home: what moved since the previous business day. Ranks every series with
// a NEW print by how unusual the move is for that series (σ of its own
// history), then lists discrete events — ABS deals priced, trust 10-Ds
// filed, BDC filings. Pinned series sit above in their own strip.

import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { getMovers } from '../../lib/api';
import { qk } from '../../lib/queryKeys';
import { usePins } from '../../lib/usePins';
import { fmtDate } from '../../lib/utils';
import type { MoverEvent } from '../../lib/types';
import Panel from '../shared/Panel';
import LoadingCursor from '../shared/LoadingCursor';
import EmptyState from '../shared/EmptyState';
import SeriesTile from './SeriesTile';

const EVENT_LABEL: Record<MoverEvent['kind'], string> = {
  abs_deal: 'ABS PRICED',
  trust_10d: 'TRUST 10-D',
  bdc_filing: 'BDC',
};

const tileGrid = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fill, minmax(190px, 1fr))',
  gap: 8,
} as const;

function EventRow({ e }: { e: MoverEvent }) {
  const title = e.url ? (
    <a href={e.url} target="_blank" rel="noreferrer" style={{ color: 'var(--text-primary)' }}>
      {e.title}
    </a>
  ) : e.route ? (
    <Link to={e.route} style={{ color: 'var(--text-primary)' }}>
      {e.title}
    </Link>
  ) : (
    e.title
  );
  return (
    <li
      style={{
        display: 'flex',
        gap: 8,
        alignItems: 'baseline',
        padding: '4px 0',
        borderBottom: '1px solid var(--border)',
        fontSize: 12,
        flexWrap: 'wrap',
      }}
    >
      <span className="mono dim" style={{ fontSize: 10, width: 46, flexShrink: 0 }}>
        {fmtDate(e.date).replace(/,? \d{4}$/, '').toUpperCase()}
      </span>
      <span className="cat-chip" style={{ color: 'var(--cat-abs)', flexShrink: 0 }}>
        {EVENT_LABEL[e.kind]}
      </span>
      <span style={{ minWidth: 0 }}>{title}</span>
      <span className="muted" style={{ fontSize: 11 }}>{e.detail}</span>
    </li>
  );
}

export function PinnedPanel() {
  const { series, isPinned, toggle } = usePins();
  if (series.length === 0) return null;
  return (
    <Panel title="Pinned" subtitle={`${series.length} SERIES · PIN FROM WHAT CHANGED OR ⌘K`}>
      <div style={tileGrid}>
        {series.map((s) => (
          <SeriesTile key={s.series_id} s={s} pinned={isPinned(s.series_id)} onTogglePin={toggle} />
        ))}
      </div>
    </Panel>
  );
}

export default function WhatChangedPanel() {
  const { data, isLoading, isError } = useQuery({
    queryKey: qk.movers,
    queryFn: () => getMovers(10).then((r) => r.data),
    refetchInterval: 10 * 60_000,
  });
  const { isPinned, toggle } = usePins();

  const since = data ? fmtDate(data.since).replace(/,? \d{4}$/, '').toUpperCase() : '';

  return (
    <Panel
      title="What Changed"
      subtitle={data ? `NEW PRINTS SINCE ${since} · RANKED BY SIZE OF SURPRISE` : undefined}
    >
      {isLoading ? (
        <LoadingCursor />
      ) : isError || !data ? (
        <EmptyState message="FAILED TO LOAD" />
      ) : (
        <>
          {data.metrics.length === 0 ? (
            <div className="muted" style={{ fontSize: 12, padding: '4px 0 8px' }}>
              No new data prints since {since.toLowerCase().replace(/^\w/, (c) => c.toUpperCase())}.
            </div>
          ) : (
            <div style={tileGrid}>
              {data.metrics.map((s) => (
                <SeriesTile key={s.series_id} s={s} pinned={isPinned(s.series_id)} onTogglePin={toggle} />
              ))}
            </div>
          )}

          {data.events.length > 0 && (
            <>
              <div
                className="muted"
                style={{ fontSize: 10, letterSpacing: '0.1em', margin: '12px 0 2px', textTransform: 'uppercase' }}
              >
                Deals &amp; filings · last 7 days
              </div>
              <ul style={{ listStyle: 'none', margin: 0, padding: 0 }}>
                {data.events.map((e) => (
                  <EventRow key={`${e.kind}|${e.date}|${e.title}`} e={e} />
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </Panel>
  );
}
