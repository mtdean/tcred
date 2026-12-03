import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { Search, X } from 'lucide-react';
import { getArticleCounts } from '../lib/api';
import { qk } from '../lib/queryKeys';
import { STATIC_MODE_ENABLED } from '../lib/staticMode';
import { loadLocal, saveLocal } from '../lib/storage';
import type { ArticleView } from '../lib/types';
import Panel from '../components/shared/Panel';
import FeedControls, {
  ALL_CATEGORIES,
  ALL_SOURCES,
  CATEGORY_OPTIONS,
  SOURCE_OPTIONS,
  categoryParam,
  sourceParam,
} from '../components/news/FeedControls';
import type { CategoryFilter, SourceFilter } from '../components/news/FeedControls';
import ArticleFeed from '../components/news/ArticleFeed';
import ArticleSearchResults from '../components/news/ArticleSearchResults';
import ArticleReaderModal from '../components/news/ArticleReaderModal';
import FeedHealthModal from '../components/news/FeedHealthModal';

export default function NewsPage() {
  const [minScore, setMinScore] = useState(3);
  const [categories, setCategories] = useState<CategoryFilter>(new Set(ALL_CATEGORIES));
  const [sources, setSources] = useState<SourceFilter>(new Set(ALL_SOURCES));
  const [healthOpen, setHealthOpen] = useState(false);
  const [readerId, setReaderId] = useState<string | null>(null);

  // Triage view — defaults to the unread inbox and is remembered per device.
  const [view, setViewState] = useState<ArticleView>(() => {
    if (STATIC_MODE_ENABLED) return 'all';
    const v = loadLocal('news:view');
    return v === 'all' || v === 'saved' || v === 'unread' ? v : 'unread';
  });
  const setView = (v: ArticleView) => {
    setViewState(v);
    saveLocal('news:view', v);
  };

  const countParams = {
    min_score: minScore,
    category: categoryParam(categories),
    source_type: sourceParam(sources),
  };
  const { data: counts } = useQuery({
    queryKey: qk.articleCounts(countParams),
    queryFn: () => getArticleCounts(countParams).then((r) => r.data),
    enabled: !STATIC_MODE_ENABLED,
  });

  // Search box drives archive search (FTS) when non-empty; debounced so we
  // don't fire a query per keystroke. ?q= pre-fills it (command palette).
  const [urlParams] = useSearchParams();
  const urlQuery = urlParams.get('q') ?? '';
  const [searchInput, setSearchInput] = useState(urlQuery);
  const [query, setQuery] = useState(urlQuery.trim());
  // A new ?q= while already on this tab (palette → "search news") replaces
  // the box's contents. Adjusted during render, not in an effect.
  const [seenUrlQuery, setSeenUrlQuery] = useState(urlQuery);
  if (urlQuery !== seenUrlQuery) {
    setSeenUrlQuery(urlQuery);
    if (urlQuery) setSearchInput(urlQuery);
  }
  useEffect(() => {
    const t = setTimeout(() => setQuery(searchInput.trim()), 300);
    return () => clearTimeout(t);
  }, [searchInput]);
  const searching = query.length >= 2;

  // Subtitle pieces — collapse to "ALL ..." when nothing is filtered out.
  const categoryLabel =
    categories.size === CATEGORY_OPTIONS.length
      ? 'ALL CATEGORIES'
      : Array.from(categories)
          .map((c) => CATEGORY_OPTIONS.find((o) => o.value === c)?.label ?? c.toUpperCase())
          .join(' · ');
  const sourceLabel =
    sources.size === SOURCE_OPTIONS.length
      ? 'ALL SOURCES'
      : Array.from(sources)
          .map((s) => SOURCE_OPTIONS.find((o) => o.value === s)?.label ?? s.toUpperCase())
          .join(' · ');

  return (
    <div className="sidebar-grid sidebar-grid--narrow">
      <Panel title="Filters">
        <FeedControls
          minScore={minScore}
          onMinScore={setMinScore}
          categories={categories}
          onCategories={setCategories}
          sources={sources}
          onSources={setSources}
          onOpenHealth={() => setHealthOpen(true)}
          view={view}
          onView={setView}
          counts={counts}
        />
      </Panel>

      <Panel
        title={
          searching
            ? 'Archive Search'
            : view === 'unread'
              ? 'News Feed — Unread'
              : view === 'saved'
                ? 'Saved for Later'
                : 'News Feed'
        }
        subtitle={
          searching
            ? `FULL-TEXT · LAST 365 DAYS · RANKED`
            : `${categoryLabel} · ${sourceLabel} · SCORE ≥ ${minScore}`
        }
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 10 }}>
          <Search size={13} style={{ color: 'var(--text-secondary)', flexShrink: 0 }} />
          <input
            className="mono"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="SEARCH ARCHIVE — FULL TEXT…"
            spellCheck={false}
            style={{
              flex: 1,
              minWidth: 0,
              background: 'var(--bg-base, transparent)',
              border: '1px solid var(--border)',
              color: 'var(--text-primary)',
              fontSize: 12,
              padding: '5px 8px',
              outline: 'none',
            }}
          />
          {searchInput && (
            <button
              className="btn"
              style={{ padding: '3px 6px' }}
              onClick={() => setSearchInput('')}
              aria-label="Clear search"
            >
              <X size={12} />
            </button>
          )}
        </div>

        {searching ? (
          <ArticleSearchResults query={query} onOpenReader={setReaderId} />
        ) : (
          <ArticleFeed
            minScore={minScore}
            category={categoryParam(categories)}
            sourceType={sourceParam(sources)}
            view={view}
            counts={counts}
            onOpenReader={setReaderId}
          />
        )}
      </Panel>

      <ArticleReaderModal articleId={readerId} onClose={() => setReaderId(null)} />
      <FeedHealthModal open={healthOpen} onOpenChange={setHealthOpen} />
    </div>
  );
}
