// Paginated article feed with inbox-style triage.
//
//   view='unread' (default) hides what you've dealt with; 'all' shows
//   everything; 'saved' is the read-later list.
//   Keyboard: J/K move · O or Enter open · E read/unread · S save ·
//             Shift+A mark everything in this filter read.
//   Touch:    swipe a card left = read, right = save (ArticleCard).
//
// Read/save changes are optimistic against the cached pages. An article
// marked read in the unread view stays on screen as a collapsed line (so
// nothing jumps, and it can be undone) until the feed next reloads.

import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { CheckCheck } from 'lucide-react';
import { getArticles, markArticlesRead, setArticleState } from '../../lib/api';
import { STATIC_MODE_ENABLED } from '../../lib/staticMode';
import { loadLocal, saveLocal } from '../../lib/storage';
import { showToast } from '../../lib/toast';
import { fmtRelative } from '../../lib/utils';
import type { Article, ArticleCounts, ArticleListResponse, ArticleView } from '../../lib/types';
import ArticleCard from './ArticleCard';
import LoadingCursor from '../shared/LoadingCursor';
import EmptyState from '../shared/EmptyState';

const PAGE = 50;
const LAST_VISIT_KEY = 'news:lastVisit';

interface Props {
  minScore: number;
  // CSV of category slugs (e.g. 'macro,credit'). Omitted = all categories.
  category?: string;
  // CSV of source-type slugs (e.g. 'wsj,ft,bloomberg'). Omitted = all sources.
  sourceType?: string;
  view?: ArticleView;
  counts?: ArticleCounts;
  // Opens the in-app reader for full-text articles.
  onOpenReader?: (id: string) => void;
}

type FeedData = { pages: ArticleListResponse[]; pageParams: number[] };
type StatePatch = { is_read?: boolean; is_saved?: boolean };

// Does an article still belong to the server-side result set of this view?
// Drives the next-page offset: after you mark 10 of 50 unread articles read,
// the server's "unread" list has shifted up by 10.
const inView = (a: Article, view: ArticleView) =>
  view === 'unread' ? a.is_read === 0 : view === 'saved' ? a.is_saved === 1 : true;

const isTyping = (t: EventTarget | null) =>
  t instanceof HTMLElement &&
  (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable);

export default function ArticleFeed({
  minScore,
  category,
  sourceType,
  view = 'all',
  counts,
  onOpenReader,
}: Props) {
  const queryClient = useQueryClient();
  const triage = !STATIC_MODE_ENABLED;
  const key = ['articles-feed', { minScore, category, sourceType, view }] as const;

  // "Since your last visit": the previous visit's timestamp is read once on
  // mount; this visit's is written when the tab is left.
  const [lastVisit] = useState(() => loadLocal(LAST_VISIT_KEY));
  useEffect(() => {
    const stamp = () => saveLocal(LAST_VISIT_KEY, new Date().toISOString());
    window.addEventListener('pagehide', stamp);
    return () => {
      window.removeEventListener('pagehide', stamp);
      stamp();
    };
  }, []);

  const { data, isLoading, isError, fetchNextPage, hasNextPage, isFetchingNextPage, dataUpdatedAt } =
    useInfiniteQuery({
      queryKey: key,
      initialPageParam: 0,
      queryFn: ({ pageParam }) =>
        getArticles({
          // Saved is one list across every filter (its count is global too).
          min_score: view === 'saved' ? 1 : minScore,
          category: view === 'saved' ? undefined : category,
          source_type: view === 'saved' ? undefined : sourceType,
          // 'all' is the server default — leave it off so static snapshots
          // (keyed by params) still resolve.
          view: view === 'all' ? undefined : view,
          limit: PAGE,
          offset: pageParam,
        }).then((r) => r.data),
      getNextPageParam: (last, all) =>
        last.items.length === last.limit
          ? all.reduce((n, p) => n + p.items.filter((a) => inView(a, view)).length, 0)
          : undefined,
    });

  const patchCache = useCallback(
    (match: (a: Article) => boolean, patch: StatePatch) => {
      queryClient.setQueriesData<FeedData>({ queryKey: ['articles-feed'] }, (old) => {
        if (!old) return old;
        return {
          ...old,
          pages: old.pages.map((p) => ({
            ...p,
            items: p.items.map((a) =>
              match(a)
                ? {
                    ...a,
                    ...(patch.is_read !== undefined && { is_read: patch.is_read ? 1 : 0 }),
                    ...(patch.is_saved !== undefined && { is_saved: patch.is_saved ? 1 : 0 }),
                  }
                : a,
            ),
          })),
        };
      });
    },
    [queryClient],
  );

  const refreshCounts = () => {
    queryClient.invalidateQueries({ queryKey: ['article-counts'] });
    // Home's story lists and watchlist hits also show read state.
    queryClient.invalidateQueries({ queryKey: ['articles'] });
    queryClient.invalidateQueries({ queryKey: ['watchlists', 'hits'] });
  };

  const setState = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: StatePatch }) => setArticleState(id, patch),
    onMutate: ({ id, patch }) => patchCache((a) => a.id === id, patch),
    onError: (_e, { id, patch }) => {
      // Roll the optimistic flip back.
      patchCache((a) => a.id === id, {
        ...(patch.is_read !== undefined && { is_read: !patch.is_read }),
        ...(patch.is_saved !== undefined && { is_saved: !patch.is_saved }),
      });
      showToast('COULD NOT SAVE ARTICLE STATE', 'error');
    },
    onSettled: refreshCounts,
  });

  const markAll = useMutation({
    mutationFn: () =>
      markArticlesRead({
        min_score: minScore,
        category,
        source_type: sourceType,
        // Only what this feed could have shown — articles that arrived after
        // it loaded stay unread.
        before: new Date(dataUpdatedAt || Date.now()).toISOString(),
      }).then((r) => r.data),
    onSuccess: ({ marked }) => {
      patchCache(() => true, { is_read: true });
      showToast(`MARKED ${marked} READ`);
      refreshCounts();
    },
    onError: () => showToast('MARK ALL READ FAILED', 'error'),
  });

  const items = useMemo(() => data?.pages.flatMap((p) => p.items) ?? [], [data]);

  const toggleRead = useCallback(
    (a: Article) => setState.mutate({ id: a.id, patch: { is_read: a.is_read !== 1 } }),
    [setState],
  );
  const toggleSave = useCallback(
    (a: Article) => setState.mutate({ id: a.id, patch: { is_saved: a.is_saved !== 1 } }),
    [setState],
  );
  const markRead = useCallback(
    (id: string) => setState.mutate({ id, patch: { is_read: true } }),
    [setState],
  );

  // ── Keyboard triage ──────────────────────────────────────────────────────
  // The selection belongs to one filter combination; changing filters drops it.
  const sig = `${minScore}|${category ?? ''}|${sourceType ?? ''}|${view}`;
  const [selState, setSelState] = useState({ sig, idx: -1 });
  const sel = selState.sig === sig ? selState.idx : -1;
  const setSel = useCallback((idx: number) => setSelState({ sig, idx }), [sig]);
  const [confirmAll, setConfirmAll] = useState(false);
  const cardEls = useRef(new Map<string, HTMLElement>());
  useEffect(() => {
    if (!confirmAll) return;
    const t = setTimeout(() => setConfirmAll(false), 4000);
    return () => clearTimeout(t);
  }, [confirmAll]);

  // The handler is registered once and reads the latest render through a ref.
  const live = useRef({ items, sel, view, setSel });
  useEffect(() => {
    live.current = { items, sel, view, setSel };
  });

  useEffect(() => {
    if (!triage) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || isTyping(e.target)) return;
      // A modal (reader, palette, feed health) owns the keyboard while open.
      if (document.querySelector('[role="dialog"]')) return;
      const { items: list, sel: cur, view: v, setSel } = live.current;
      if (list.length === 0) return;
      const k = e.key.toLowerCase();

      const move = (to: number) => {
        const next = Math.max(0, Math.min(list.length - 1, to));
        setSel(next);
        cardEls.current.get(list[next].id)?.scrollIntoView({ block: 'nearest' });
      };
      // In the unread view, skip past rows already collapsed as read.
      const step = (dir: 1 | -1) => {
        let i = cur + dir;
        if (v === 'unread') {
          while (i >= 0 && i < list.length && list[i].is_read === 1) i += dir;
          if (i < 0 || i >= list.length) return;
        }
        move(i);
      };

      if (k === 'a' && e.shiftKey) {
        e.preventDefault();
        setConfirmAll(true);
        return;
      }
      if (e.shiftKey) return;
      if (k === 'j') return void (e.preventDefault(), step(1));
      if (k === 'k') return void (e.preventDefault(), step(-1));

      const a = list[cur];
      if (!a) return;
      if (k === 'e' || k === 'm') {
        e.preventDefault();
        toggleRead(a);
        if (a.is_read !== 1) step(1); // just marked read → on to the next
      } else if (k === 's') {
        e.preventDefault();
        toggleSave(a);
      } else if (k === 'o' || k === 'enter') {
        e.preventDefault();
        if (a.is_read !== 1) markRead(a.id);
        if (onOpenReader && a.has_full_text) onOpenReader(a.id);
        else window.open(a.url, '_blank', 'noopener,noreferrer');
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [triage, toggleRead, toggleSave, markRead, onOpenReader]);

  if (isLoading) return <LoadingCursor />;
  if (isError) return <EmptyState message="FAILED TO LOAD FEED" />;

  if (items.length === 0) {
    return (
      <EmptyState
        message={
          view === 'unread'
            ? 'ALL CAUGHT UP — NOTHING UNREAD IN THIS FILTER'
            : view === 'saved'
              ? 'NOTHING SAVED YET — BOOKMARK AN ARTICLE (OR SWIPE RIGHT) TO KEEP IT HERE'
              : 'NO ARTICLES MATCH THESE FILTERS'
        }
      />
    );
  }

  const isNew = (a: Article) => Boolean(lastVisit && a.fetched_at > lastVisit);
  const newCount = lastVisit ? items.filter((a) => isNew(a) && a.is_read === 0).length : 0;
  // The feed is newest-first, so new arrivals lead; draw the line where the
  // leading run of them ends.
  let dividerAt = -1;
  if (lastVisit && isNew(items[0])) {
    dividerAt = items.findIndex((a) => !isNew(a));
  }
  const unread = counts?.unread ?? items.filter((a) => a.is_read === 0).length;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      {triage && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 8,
            flexWrap: 'wrap',
            fontSize: 11,
          }}
        >
          <span className="muted mono" style={{ letterSpacing: '0.05em' }}>
            <span style={{ color: unread ? 'var(--text-accent)' : 'var(--positive)' }}>
              {unread.toLocaleString()} UNREAD
            </span>
            {newCount > 0 && (
              <span style={{ color: 'var(--positive)' }}> · {newCount} NEW SINCE LAST VISIT</span>
            )}
            <span className="dim kbd-hint"> · J/K MOVE · E READ · S SAVE · O OPEN</span>
          </span>
          {view !== 'saved' && unread > 0 && (
            <button
              className="btn"
              disabled={markAll.isPending}
              onClick={() => {
                if (confirmAll) {
                  setConfirmAll(false);
                  markAll.mutate();
                } else {
                  setConfirmAll(true);
                }
              }}
              title="Mark every unread article in this filter as read (Shift+A)"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 5,
                ...(confirmAll && {
                  color: 'var(--text-accent)',
                  borderColor: 'var(--text-accent)',
                }),
              }}
            >
              <CheckCheck size={12} />
              {markAll.isPending
                ? 'MARKING'
                : confirmAll
                  ? `CONFIRM — MARK ${unread.toLocaleString()} READ`
                  : 'MARK ALL READ'}
            </button>
          )}
        </div>
      )}

      {items.map((a, i) => (
        <Fragment key={a.id}>
          {i === dividerAt && i > 0 && (
            <div
              className="mono"
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                fontSize: 10,
                letterSpacing: '0.1em',
                color: 'var(--positive)',
              }}
            >
              <span style={{ flex: 1, height: 1, background: 'var(--positive)', opacity: 0.5 }} />
              ▲ NEW SINCE YOUR LAST VISIT ({fmtRelative(lastVisit).toUpperCase()})
              <span style={{ flex: 1, height: 1, background: 'var(--positive)', opacity: 0.5 }} />
            </div>
          )}
          <ArticleCard
            article={a}
            onRead={markRead}
            onOpenReader={onOpenReader}
            onToggleRead={triage ? toggleRead : undefined}
            onToggleSave={triage ? toggleSave : undefined}
            selected={i === sel}
            collapsed={view === 'unread' && a.is_read === 1}
            isNew={isNew(a)}
            cardRef={(el) => {
              if (el) cardEls.current.set(a.id, el);
              else cardEls.current.delete(a.id);
            }}
          />
        </Fragment>
      ))}

      {hasNextPage && (
        <button
          className="btn"
          onClick={() => fetchNextPage()}
          disabled={isFetchingNextPage}
          style={{ alignSelf: 'center', marginTop: 4, padding: '5px 16px' }}
        >
          {isFetchingNextPage ? 'LOADING' : 'LOAD MORE'}
        </button>
      )}
    </div>
  );
}
