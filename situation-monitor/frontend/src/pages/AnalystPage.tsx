// Analyst page: monthly macro/credit briefing + chat-with-briefing interface.
// Chat history is ephemeral (held in component state) — refresh = new session.

import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { Send, Sparkles, RefreshCw } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  chatWithBriefing,
  generateBriefing,
  getBriefing,
  getLatestBriefing,
  listBriefings,
  type Briefing,
  type BriefingChatMessage,
} from '../lib/api';
import { qk } from '../lib/queryKeys';
import { STATIC_MODE_ENABLED, staticDisabledProps } from '../lib/staticMode';
import { fmtDateTime } from '../lib/utils';
import Panel from '../components/shared/Panel';
import LoadingCursor from '../components/shared/LoadingCursor';
import DeskMemos from '../components/shared/DeskMemos';
import type { DeskEvaluation, DeskMemoEntry } from '../lib/types';

function errMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const detail = err.response?.data?.detail;
    if (typeof detail === 'string') return detail;
    if (err.response?.status === 404) return 'No briefing yet — generate one first.';
    if (err.response?.status) return `Request failed (${err.response.status}).`;
  }
  return 'Something went wrong.';
}

const SEVERITY_COLOR: Record<string, string> = {
  warn: 'var(--warning)',
  watch: 'var(--neutral)',
  info: 'var(--text-secondary)',
};

export default function AnalystPage() {
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const { data: list } = useQuery({
    queryKey: qk.briefings,
    queryFn: () => listBriefings(30).then((r) => r.data.items),
  });

  // Default to the most recent briefing in the list.
  useEffect(() => {
    if (!selectedId && list && list.length > 0) setSelectedId(list[0].id);
  }, [list, selectedId]);

  const briefingQuery = useQuery({
    queryKey: selectedId ? qk.briefing(selectedId) : qk.latestBriefing,
    queryFn: () =>
      (selectedId ? getBriefing(selectedId) : getLatestBriefing()).then((r) => r.data),
    enabled: !!list, // wait for the list to resolve before fetching the body
    retry: false,
  });

  const generate = useMutation<Briefing, unknown, void>({
    mutationFn: () => generateBriefing().then((r) => r.data),
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: qk.briefings });
      setSelectedId(data.id);
    },
  });

  const briefing = briefingQuery.data;

  return (
    <div className="stack">
      <div className="sidebar-grid">
        <BriefingArchive
          list={list ?? []}
          selectedId={selectedId}
          onSelect={setSelectedId}
          onGenerate={() => generate.mutate()}
          generating={generate.isPending}
        />

        <Panel
          title="Analyst Briefing"
          subtitle={
            briefing
              ? `${briefing.period_label} · ${fmtDateTime(briefing.generated_at)} · ${briefing.model}`
              : 'No briefing loaded'
          }
        >
          {generate.isPending && (
            <span className="loading-cursor muted">
              SEVEN DESKS WRITING MEMOS, THEN THE EVALUATOR — A FEW MINUTES
            </span>
          )}

          {!generate.isPending && generate.isError && (
            <div className="muted" style={{ fontSize: 12, marginBottom: 8 }}>
              <span style={{ color: 'var(--warning)' }}>⚠ </span>
              {errMessage(generate.error)}
            </div>
          )}

          {!generate.isPending && briefingQuery.isLoading && (
            <span className="loading-cursor muted">LOADING</span>
          )}

          {!generate.isPending && !briefingQuery.isLoading && !briefing && (
            <div className="muted" style={{ fontSize: 12 }}>
              No briefings yet. Click GENERATE to build the first one.
            </div>
          )}

          {!generate.isPending && briefing && (
            <BriefingBody briefing={briefing} />
          )}
        </Panel>
      </div>

      {/* Chat needs a live backend + tokens — briefings stay readable on the
          static gh-pages build, but the ask-the-analyst box is hidden. */}
      {briefing && !STATIC_MODE_ENABLED && <ChatPanel briefingId={briefing.id} />}
    </div>
  );
}

// ─── Archive sidebar ────────────────────────────────────────────────────────
function BriefingArchive({
  list,
  selectedId,
  onSelect,
  onGenerate,
  generating,
}: {
  list: { id: string; period_label: string; generated_at: string; preview: string }[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onGenerate: () => void;
  generating: boolean;
}) {
  return (
    <Panel
      title="Archive"
      className="analyst-archive"
      subtitle={`${list.length} BRIEFINGS`}
      actions={
        <button
          className="btn"
          onClick={onGenerate}
          disabled={generating}
          title="Build a new briefing (uses Claude Opus 4.7 tokens)"
          style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
          {...staticDisabledProps()}
        >
          <Sparkles size={12} />
          {generating ? 'GENERATING' : 'GENERATE'}
        </button>
      }
      bodyStyle={{ padding: 0 }}
    >
      <div className="archive-list" style={{ display: 'flex', flexDirection: 'column' }}>
        {list.length === 0 && (
          <div className="muted" style={{ padding: 12, fontSize: 12 }}>
            No briefings yet.
          </div>
        )}
        {list.map((b) => {
          const active = b.id === selectedId;
          return (
            <button
              key={b.id}
              onClick={() => onSelect(b.id)}
              className="archive-item"
              style={{
                textAlign: 'left',
                padding: '8px 12px',
                border: 'none',
                borderBottom: '1px solid var(--border)',
                background: active ? 'var(--bg-panel-alt)' : 'transparent',
                color: 'var(--text-primary)',
                cursor: 'pointer',
                fontFamily: 'inherit',
              }}
            >
              <div style={{ fontSize: 11, fontWeight: 'bold' }}>{b.period_label}</div>
              <div className="muted" style={{ fontSize: 10 }}>
                {fmtDateTime(b.generated_at)}
              </div>
              <div
                className="muted"
                style={{
                  fontSize: 10,
                  marginTop: 4,
                  display: '-webkit-box',
                  WebkitLineClamp: 2,
                  WebkitBoxOrient: 'vertical',
                  overflow: 'hidden',
                }}
              >
                {b.preview}…
              </div>
            </button>
          );
        })}
      </div>
    </Panel>
  );
}

// ─── Briefing body + watch list ─────────────────────────────────────────────
function BriefingBody({ briefing }: { briefing: Briefing }) {
  // Desk briefings carry every desk memo + the evaluator's conflicts/grades
  // in their snapshot; legacy single-call briefings don't.
  const snap = briefing.snapshot as
    | ({ kind?: string; memos?: DeskMemoEntry[] } & Partial<DeskEvaluation>)
    | undefined;
  const deskRun = snap?.kind === 'desk_run' && snap.memos
    ? { memos: snap.memos, conflicts: snap.conflicts ?? [], desk_grades: snap.desk_grades ?? [] }
    : null;
  return (
    <div>
      <div
        className="md-body"
        style={{
          fontSize: 13,
          lineHeight: 1.55,
          marginBottom: briefing.watch_items?.length ? 16 : 0,
        }}
      >
        <ReactMarkdown remarkPlugins={[remarkGfm]}>
          {briefing.briefing_md}
        </ReactMarkdown>
      </div>

      {briefing.watch_items && briefing.watch_items.length > 0 && (
        <div
          style={{
            borderTop: '1px solid var(--border)',
            paddingTop: 10,
            marginTop: 12,
          }}
        >
          <div
            className="muted"
            style={{ fontSize: 10, marginBottom: 6, letterSpacing: 1 }}
          >
            WATCH LIST
          </div>
          {briefing.watch_items.map((w, i) => (
            <div
              key={i}
              style={{
                display: 'flex',
                gap: 8,
                fontSize: 12,
                marginBottom: 6,
                alignItems: 'baseline',
                flexWrap: 'wrap',
              }}
            >
              <span
                style={{
                  color: SEVERITY_COLOR[w.severity] || 'var(--text-secondary)',
                  fontSize: 10,
                  textTransform: 'uppercase',
                  letterSpacing: 1,
                  minWidth: 48,
                }}
              >
                {w.severity}
              </span>
              {w.status && w.status !== 'continuing' && (
                <span
                  className="mono"
                  title="Compared with the previous digest and briefing watch lists"
                  style={{ fontSize: 9, color: w.status === 'escalated' ? 'var(--negative)' : 'var(--text-accent)' }}
                >
                  {w.status.toUpperCase()}
                </span>
              )}
              <span style={{ fontWeight: 'bold' }}>{w.title}</span>
              <span className="muted">— {w.why}</span>
              {w.desks && w.desks.length > 0 && (
                <span className="mono dim" style={{ fontSize: 9 }}>[{w.desks.join(', ')}]</span>
              )}
            </div>
          ))}
        </div>
      )}

      {deskRun && (
        <div style={{ borderTop: '1px solid var(--border)', paddingTop: 10, marginTop: 12 }}>
          <DeskMemos memos={deskRun.memos} evaluation={deskRun} />
        </div>
      )}
    </div>
  );
}

// ─── Chat panel ──────────────────────────────────────────────────────────────
function ChatPanel({ briefingId }: { briefingId: string }) {
  const [history, setHistory] = useState<BriefingChatMessage[]>([]);
  const [draft, setDraft] = useState('');
  const [error, setError] = useState<string | null>(null);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // Auto-grow the textarea with its content (capped via CSS max-height).
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight}px`;
  }, [draft]);

  // Reset chat when the user picks a different briefing.
  useEffect(() => {
    setHistory([]);
    setError(null);
  }, [briefingId]);

  useEffect(() => {
    const el = scrollerRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [history.length]);

  const chat = useMutation({
    mutationFn: (message: string) => chatWithBriefing(briefingId, message, history).then((r) => r.data),
    onSuccess: (data, message) => {
      const consulted = (data.tool_calls ?? [])
        .filter((c) => c.name === 'ask_desk')
        .map((c) => String((c.input as { desk?: string }).desk ?? ''));
      setHistory((prev) => [
        ...prev,
        { role: 'user', content: message },
        { role: 'assistant', content: data.reply, consulted },
      ]);
      setDraft('');
      setError(null);
    },
    onError: (err) => setError(errMessage(err)),
  });

  const send = () => {
    const text = draft.trim();
    if (!text || chat.isPending) return;
    chat.mutate(text);
  };

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    send();
  };

  return (
    <Panel
      title="Chat with the Analyst"
      subtitle={history.length > 0 ? `${history.length / 2} TURNS · EPHEMERAL` : 'EPHEMERAL — no history persisted'}
      actions={
        history.length > 0 ? (
          <button
            className="btn"
            onClick={() => {
              setHistory([]);
              setError(null);
            }}
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
          >
            <RefreshCw size={12} />
            RESET
          </button>
        ) : null
      }
    >
      <div ref={scrollerRef} className="chat-scroller">
        {history.length === 0 && !chat.isPending && (
          <div className="muted" style={{ fontSize: 12 }}>
            Ask about anything in the briefing or the underlying data. The analyst
            answers from the desk memos and consults a specialist desk (Credit,
            Consumer, ABF, Global, Models…) when a question needs its depth.
          </div>
        )}

        {history.map((m, i) => (
          <div key={i} style={{ marginBottom: 12, fontSize: 12, lineHeight: 1.5 }}>
            <div
              className="muted"
              style={{ fontSize: 10, letterSpacing: 1, marginBottom: 2 }}
            >
              {m.role === 'user' ? 'YOU' : 'ANALYST'}
              {m.consulted && m.consulted.length > 0 && ` · CONSULTED ${m.consulted.join(', ').toUpperCase()}`}
            </div>
            {m.role === 'user' ? (
              // User input stays plain — show their literal text.
              <div style={{ whiteSpace: 'pre-wrap' }}>{m.content}</div>
            ) : (
              <div className="md-body">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>
                  {m.content}
                </ReactMarkdown>
              </div>
            )}
          </div>
        ))}

        {chat.isPending && (
          <div style={{ fontSize: 12 }}>
            <div
              className="muted"
              style={{ fontSize: 10, letterSpacing: 1, marginBottom: 2 }}
            >
              ANALYST
            </div>
            <LoadingCursor />
          </div>
        )}

        {error && (
          <div style={{ fontSize: 12, color: 'var(--warning)' }}>⚠ {error}</div>
        )}
      </div>

      <form onSubmit={onSubmit} className="chat-form">
        <textarea
          ref={inputRef}
          rows={1}
          className="chat-input"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            // Enter sends; Shift+Enter inserts a newline (desktop). On touch
            // keyboards Enter just wraps — the SEND button is the submit path.
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              send();
            }
          }}
          placeholder="Ask the analyst…"
          disabled={chat.isPending}
          {...staticDisabledProps()}
        />
        <button
          type="submit"
          className="btn"
          disabled={chat.isPending || !draft.trim()}
          style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
          {...staticDisabledProps()}
        >
          <Send size={12} />
          SEND
        </button>
      </form>
    </Panel>
  );
}
