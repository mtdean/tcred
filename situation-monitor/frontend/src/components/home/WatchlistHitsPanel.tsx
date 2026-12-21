// Home: what's new for each watchlist in the last 72h — unread articles
// (junk publishers and entity-check rejects already removed), new EDGAR
// filings, new regulatory actions. Opening an article marks it read, so the
// panel empties as you work through it.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { getWatchlistHits, listWatchlists, setArticleState } from '../../lib/api';
import { qk } from '../../lib/queryKeys';
import { STATIC_MODE_ENABLED } from '../../lib/staticMode';
import { fmtRelative } from '../../lib/utils';
import type { WatchlistHit } from '../../lib/types';
import Panel from '../shared/Panel';
import LoadingCursor from '../shared/LoadingCursor';

const row = {
  padding: '4px 0',
  borderBottom: '1px solid var(--border)',
  fontSize: 12,
} as const;

function HitGroup({ hit, onOpenArticle }: { hit: WatchlistHit; onOpenArticle: (id: string) => void }) {
  const c = hit.counts;
  const parts = [
    c.articles && `${c.articles} NEWS`,
    c.edgar_filings && `${c.edgar_filings} FILING${c.edgar_filings > 1 ? 'S' : ''}`,
    c.regulatory_actions && `${c.regulatory_actions} REG`,
  ].filter(Boolean);
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'baseline' }}>
        <Link to="/watchlists" style={{ color: 'var(--text-accent)', fontSize: 12, letterSpacing: '0.04em' }}>
          {hit.watchlist.name.toUpperCase()}
        </Link>
        <span className="mono muted" style={{ fontSize: 10, whiteSpace: 'nowrap' }}>
          {parts.join(' · ')}
        </span>
      </div>
      <ul style={{ listStyle: 'none', margin: '2px 0 0', padding: 0 }}>
        {hit.articles.map((a) => (
          <li key={a.id} style={row}>
            <a
              href={a.url}
              target="_blank"
              rel="noreferrer"
              onClick={() => onOpenArticle(a.id)}
              style={{ color: 'var(--text-primary)' }}
            >
              {a.title}
            </a>
            <div className="muted" style={{ fontSize: 10 }}>
              {a.publisher ?? a.feed_name} · {fmtRelative(a.published_at ?? a.fetched_at)}
            </div>
          </li>
        ))}
        {hit.edgar_filings.map((f) => (
          <li key={f.accession_no} style={row}>
            <span className="cat-chip" style={{ color: 'var(--cat-abs)', marginRight: 6 }}>{f.form_type}</span>
            <a href={f.url} target="_blank" rel="noreferrer" style={{ color: 'var(--text-primary)' }}>
              {f.company_name}
            </a>
            <span className="muted" style={{ fontSize: 10 }}> · {f.filed_at.slice(0, 10)}</span>
          </li>
        ))}
        {hit.regulatory_actions.map((r) => (
          <li key={r.id} style={row}>
            <span className="cat-chip" style={{ color: 'var(--cat-macro)', marginRight: 6 }}>{r.agency}</span>
            <a href={r.html_url} target="_blank" rel="noreferrer" style={{ color: 'var(--text-primary)' }}>
              {r.title}
            </a>
          </li>
        ))}
      </ul>
      {c.total > hit.articles.length + hit.edgar_filings.length + hit.regulatory_actions.length && (
        <Link to="/watchlists" className="muted" style={{ fontSize: 10 }}>
          + more on the Watchlists tab
        </Link>
      )}
    </div>
  );
}

export default function WatchlistHitsPanel() {
  const queryClient = useQueryClient();
  const hitsQ = useQuery({
    queryKey: qk.watchlistHits,
    queryFn: () => getWatchlistHits(72).then((r) => r.data),
    refetchInterval: 10 * 60_000,
  });
  // Shares the Watchlists tab's cache — only used to tell "no watchlists"
  // from "nothing new".
  const listsQ = useQuery({
    queryKey: qk.watchlists,
    queryFn: () => listWatchlists().then((r) => r.data.items),
  });

  const markRead = useMutation({
    mutationFn: (id: string) => setArticleState(id, { is_read: true }),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: qk.watchlistHits });
      queryClient.invalidateQueries({ queryKey: ['article-counts'] });
      queryClient.invalidateQueries({ queryKey: ['articles-feed'] });
    },
  });

  const hits = hitsQ.data?.hits ?? [];
  const total = hits.reduce((n, h) => n + h.counts.total, 0);
  const nLists = listsQ.data?.length;

  return (
    <Panel title="Watchlist Hits" subtitle={total ? `${total} NEW · LAST 72H` : 'LAST 72H'}>
      {hitsQ.isLoading ? (
        <LoadingCursor />
      ) : hits.length === 0 ? (
        <div className="muted" style={{ fontSize: 12 }}>
          {nLists === 0 ? (
            <>
              No watchlists yet. <Link to="/watchlists">Create one</Link> (an issuer, a sponsor, a
              theme) and new matches will show up here and in the morning push.
            </>
          ) : (
            'Nothing new on your watchlists.'
          )}
        </div>
      ) : (
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))',
            gap: '12px 20px',
          }}
        >
          {hits.map((h) => (
            <HitGroup
              key={h.watchlist.id}
              hit={h}
              onOpenArticle={(id) => !STATIC_MODE_ENABLED && markRead.mutate(id)}
            />
          ))}
        </div>
      )}
    </Panel>
  );
}
