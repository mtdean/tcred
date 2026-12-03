// Compact terminal-style article card: chip, title, metadata, snippet, score, tags.
// Clicking the title opens the source in a new tab and marks the article read.
//
// Triage: when onToggleRead / onToggleSave are supplied the card grows a
// ✓ (read) and bookmark (save) button, and on touch screens can be swiped —
// left to mark read, right to save. A card that is `collapsed` (already
// dealt with in the unread view) shrinks to a single dim line so the list
// doesn't jump under your thumb; it disappears on the next reload.

import { useRef, useState } from 'react';
import type { CSSProperties, Ref, TouchEvent } from 'react';
import { Bookmark, Check, ExternalLink, Undo2 } from 'lucide-react';
import type { Article } from '../../lib/types';
import { fmtRelative } from '../../lib/utils';
import CategoryChip from '../shared/CategoryChip';
import SourceChip from '../shared/SourceChip';
import ScoreDots from '../shared/ScoreDots';

interface Props {
  article: Article;
  onRead: (id: string) => void;
  // When set and the article has a stored body, clicking the title opens the
  // in-app reader instead of the source site (the link icon still does).
  onOpenReader?: (id: string) => void;
  onToggleRead?: (a: Article) => void;
  onToggleSave?: (a: Article) => void;
  selected?: boolean;
  collapsed?: boolean;
  // Arrived since the user's last visit to the News tab.
  isNew?: boolean;
  cardRef?: Ref<HTMLElement>;
}

function parseTags(raw: string | null): string[] {
  if (!raw) return [];
  try {
    const v = JSON.parse(raw);
    return Array.isArray(v) ? v.map(String) : [];
  } catch {
    return [];
  }
}

const SWIPE_COMMIT = 72; // px of horizontal travel that commits the action
const SWIPE_MAX = 120;

const iconBtn: CSSProperties = {
  background: 'transparent',
  border: 'none',
  padding: 4,
  margin: -4,
  cursor: 'pointer',
  display: 'inline-flex',
  color: 'var(--text-secondary)',
};

export default function ArticleCard({
  article: a,
  onRead,
  onOpenReader,
  onToggleRead,
  onToggleSave,
  selected = false,
  collapsed = false,
  isNew = false,
  cardRef,
}: Props) {
  const read = a.is_read === 1;
  const saved = a.is_saved === 1;
  const tags = parseTags(a.relevance_tags);
  const hasReader = Boolean(onOpenReader && a.has_full_text);

  // Horizontal swipe. `touch-action: pan-y` on the card leaves vertical
  // scrolling to the browser and hands us the horizontal component.
  const [dx, setDx] = useState(0);
  const touch = useRef<{ x: number; y: number; axis: 'h' | 'v' | null } | null>(null);
  const swipeable = Boolean(onToggleRead || onToggleSave);

  const onTouchStart = (e: TouchEvent) => {
    if (!swipeable) return;
    touch.current = { x: e.touches[0].clientX, y: e.touches[0].clientY, axis: null };
  };
  const onTouchMove = (e: TouchEvent) => {
    const t = touch.current;
    if (!t) return;
    const mx = e.touches[0].clientX - t.x;
    const my = e.touches[0].clientY - t.y;
    if (t.axis === null && (Math.abs(mx) > 10 || Math.abs(my) > 10)) {
      t.axis = Math.abs(mx) > Math.abs(my) * 1.5 ? 'h' : 'v';
    }
    if (t.axis === 'h') setDx(Math.max(-SWIPE_MAX, Math.min(SWIPE_MAX, mx)));
  };
  const onTouchEnd = () => {
    const t = touch.current;
    touch.current = null;
    if (t?.axis === 'h') {
      if (dx <= -SWIPE_COMMIT) onToggleRead?.(a);
      else if (dx >= SWIPE_COMMIT) onToggleSave?.(a);
    }
    setDx(0);
  };

  const open = () => {
    if (!read) onRead(a.id);
    if (hasReader) {
      onOpenReader!(a.id);
    } else {
      window.open(a.url, '_blank', 'noopener,noreferrer');
    }
  };

  const border = selected ? 'var(--text-accent)' : 'var(--border)';

  if (collapsed) {
    return (
      <article
        ref={cardRef}
        style={{
          border: `1px solid ${border}`,
          background: 'var(--bg-panel)',
          padding: '4px 10px',
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          opacity: 0.55,
        }}
      >
        <Check size={11} style={{ color: 'var(--positive)', flexShrink: 0 }} />
        <span
          className="dim"
          style={{
            fontSize: 12,
            flex: 1,
            minWidth: 0,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {a.title}
        </span>
        {onToggleRead && (
          <button
            style={iconBtn}
            onClick={() => onToggleRead(a)}
            title="Mark unread"
            aria-label="Mark unread"
          >
            <Undo2 size={12} />
          </button>
        )}
      </article>
    );
  }

  const committing = Math.abs(dx) >= SWIPE_COMMIT;

  return (
    <div style={{ position: 'relative', overflow: 'hidden' }}>
      {/* Swipe underlay — the label for whichever action the drag is heading to. */}
      {dx !== 0 && (
        <div
          aria-hidden
          style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: dx > 0 ? 'flex-start' : 'flex-end',
            padding: '0 14px',
            fontSize: 11,
            letterSpacing: '0.1em',
            color: committing ? 'var(--bg-primary)' : 'var(--text-secondary)',
            background: committing
              ? dx > 0
                ? 'var(--text-accent)'
                : 'var(--positive)'
              : 'var(--bg-panel-alt)',
          }}
        >
          {dx > 0 ? (saved ? 'UNSAVE' : 'SAVE') : read ? 'UNREAD' : 'READ'}
        </div>
      )}

      <article
        ref={cardRef}
        onTouchStart={onTouchStart}
        onTouchMove={onTouchMove}
        onTouchEnd={onTouchEnd}
        onTouchCancel={onTouchEnd}
        style={{
          position: 'relative',
          border: `1px solid ${border}`,
          background: 'var(--bg-panel)',
          padding: '8px 10px',
          transform: dx ? `translateX(${dx}px)` : undefined,
          transition: dx ? undefined : 'transform 0.15s ease-out',
          touchAction: swipeable ? 'pan-y' : undefined,
        }}
      >
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', justifyContent: 'space-between' }}>
          <div style={{ display: 'flex', gap: 6, alignItems: 'center', minWidth: 0, flexWrap: 'wrap' }}>
            {isNew && !read && (
              <span
                className="mono"
                title="Arrived since your last visit"
                style={{ fontSize: 9, color: 'var(--positive)', letterSpacing: '0.08em' }}
              >
                ● NEW
              </span>
            )}
            <SourceChip feedName={a.feed_name} sourceType={a.source_type} />
            <CategoryChip category={a.feed_category} />
            {a.n_sources != null && a.n_sources > 1 && (
              <span
                className="cat-chip mono"
                title={
                  a.other_sources && a.other_sources.length > 0
                    ? `Also: ${a.other_sources.join(', ')}`
                    : `Covered by ${a.n_sources} sources`
                }
                style={{
                  fontSize: 9,
                  color: 'var(--text-secondary)',
                  border: '1px solid var(--border-bright)',
                  padding: '0 5px',
                }}
              >
                +{a.n_sources - 1} SOURCES
              </span>
            )}
          </div>
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexShrink: 0 }}>
            <ScoreDots score={a.relevance_score} />
            {onToggleSave && (
              <button
                style={{ ...iconBtn, color: saved ? 'var(--text-accent)' : 'var(--text-secondary)' }}
                onClick={() => onToggleSave(a)}
                title={saved ? 'Remove from saved (S)' : 'Save for later (S)'}
                aria-label={saved ? 'Remove from saved' : 'Save for later'}
                aria-pressed={saved}
              >
                <Bookmark size={13} fill={saved ? 'currentColor' : 'none'} />
              </button>
            )}
            {onToggleRead && (
              <button
                style={{ ...iconBtn, color: read ? 'var(--positive)' : 'var(--text-secondary)' }}
                onClick={() => onToggleRead(a)}
                title={read ? 'Mark unread (E)' : 'Mark read (E)'}
                aria-label={read ? 'Mark unread' : 'Mark read'}
                aria-pressed={read}
              >
                <Check size={13} />
              </button>
            )}
            <a href={a.url} target="_blank" rel="noreferrer" title="Open source" onClick={() => !read && onRead(a.id)}>
              <ExternalLink size={12} />
            </a>
          </div>
        </div>

        <div
          onClick={open}
          style={{
            cursor: 'pointer',
            fontSize: 13,
            marginTop: 5,
            color: read ? 'var(--text-dim)' : 'var(--text-primary)',
          }}
        >
          {a.title}
        </div>

        <div className="muted" style={{ fontSize: 11, marginTop: 3 }}>
          {fmtRelative(a.published_at ?? a.fetched_at)}
          {a.publisher && (
            <span style={{ color: 'var(--text-secondary)' }}> · {a.publisher}</span>
          )}
          {hasReader && (
            <span style={{ color: 'var(--text-secondary)' }}> · FULL TEXT</span>
          )}
        </div>

        {a.ai_summary ? (
          <p
            className="prose"
            style={{
              fontSize: 12,
              margin: '5px 0 0',
              padding: '4px 8px',
              color: 'var(--text-secondary)',
              borderLeft: '2px solid var(--border-bright)',
              display: '-webkit-box',
              WebkitLineClamp: 4,
              WebkitBoxOrient: 'vertical',
              overflow: 'hidden',
            }}
            title="AI summary of the full article"
          >
            {a.ai_summary}
          </p>
        ) : (
          a.snippet && (
            <p
              className="prose muted"
              style={{
                fontSize: 12,
                margin: '5px 0 0',
                display: '-webkit-box',
                WebkitLineClamp: 2,
                WebkitBoxOrient: 'vertical',
                overflow: 'hidden',
              }}
            >
              {a.snippet}
            </p>
          )
        )}

        {tags.length > 0 && (
          <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', marginTop: 6 }}>
            {tags.map((t) => (
              <span
                key={t}
                className="mono"
                style={{
                  fontSize: 9,
                  color: 'var(--text-secondary)',
                  border: '1px solid var(--border)',
                  padding: '0 5px',
                  borderRadius: 2,
                }}
              >
                {t}
              </span>
            ))}
          </div>
        )}
      </article>
    </div>
  );
}
