// ⌘K command palette: jump to any tab, sub-tab or data series, pin a series
// to Home, or hand the query to news search / entity lookup. Opens with
// ⌘K / Ctrl+K, with "/" when not typing, or from the TopBar button (touch).
//
// Series come from /fred/latest (the same cached query the Macro tab uses),
// which carries each series' home route.

import { useEffect, useMemo, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import {
  Building2,
  CornerDownLeft,
  LineChart,
  Newspaper,
  PanelTop,
  Pin,
  RefreshCw,
  Search,
} from "lucide-react";
import { getFredLatest } from "../../lib/api";
import { qk } from "../../lib/queryKeys";
import { STATIC_MODE_ENABLED } from "../../lib/staticMode";
import { usePins } from "../../lib/usePins";
import { useTabRefresh } from "../../lib/useTabRefresh";

interface Item {
  id: string;
  kind: "page" | "series" | "action";
  label: string;
  hint?: string;
  // Extra text that matches the query but isn't shown (ids, synonyms).
  keywords?: string;
  icon: React.ReactNode;
  run: () => void;
  seriesId?: string;
}

interface LatestRow {
  series_id: string;
  label: string;
  category: string;
  route?: string;
}

const PAGES: {
  to: string;
  label: string;
  hint?: string;
  keywords?: string;
  live?: boolean;
}[] = [
  { to: "/", label: "Home", keywords: "digest brief what changed pinned" },
  { to: "/news", label: "News", keywords: "articles feed unread inbox saved" },
  { to: "/markets", label: "Markets", keywords: "etf prices vix spreads" },
  { to: "/macro", label: "Macro", keywords: "fred indicators" },
  {
    to: "/macro?cat=growth",
    label: "Macro › Recession & Growth",
    keywords: "sahm claims activity",
  },
  {
    to: "/macro?cat=rates",
    label: "Macro › Rates & Conditions",
    keywords: "curve financial stress liquidity inflation",
  },
  {
    to: "/macro?cat=consumer",
    label: "Macro › Consumer",
    keywords: "scorecard delinquency charge-off auto card trust 10-d",
  },
  {
    to: "/macro?cat=smb",
    label: "Macro › Business & SMB",
    keywords: "sba nfib small business",
  },
  {
    to: "/macro?cat=corporate",
    label: "Macro › Corporate & Leveraged",
    keywords: "clo leveraged decompression interest coverage",
  },
  {
    to: "/macro?cat=banks",
    label: "Macro › Banks & Credit Supply",
    keywords: "h8 sloos lending standards credit impulse",
  },
  { to: "/forecasts", label: "Forecasts", keywords: "model ensemble overview" },
  { to: "/global", label: "Global", keywords: "international europe asia canada australia japan china uk credit cycle bis heatmap" },
  {
    to: "/forecasts?view=credit",
    label: "Forecasts › Credit",
    keywords: "spread outlook default",
  },
  {
    to: "/forecasts?view=rates",
    label: "Forecasts › Rates & Macro",
    keywords: "policy path term premium",
  },
  {
    to: "/forecasts?view=stress",
    label: "Forecasts › Stress Lab",
    keywords: "scenario sliders tranche consumer segments",
  },
  {
    to: "/forecasts?view=playbook",
    label: "Forecasts › ABF Playbook",
    keywords: "structures spread per cushion",
  },
  { to: "/forecasts?view=consumer", label: "Forecasts › Consumer Watch" },
  {
    to: "/forecasts?view=history",
    label: "Forecasts › History",
    keywords: "track record",
  },
  {
    to: "/private-credit",
    label: "Private Credit",
    keywords: "bdc non-accruals sector marks floating rate",
  },
  {
    to: "/regulatory",
    label: "Regulatory",
    keywords: "federal register cfpb occ sec fdic",
  },
  { to: "/analyst", label: "Analyst", keywords: "briefing chat" },
  { to: "/watchlists", label: "Watchlists", keywords: "saved searches alerts" },
  {
    to: "/lookup",
    label: "Lookup",
    keywords: "entity issuer company",
    live: true,
  },
];

const MAX_RESULTS = 40;

// Every query word must appear somewhere; earlier/word-start matches rank higher.
function score(haystack: string, label: string, words: string[]): number {
  let total = 0;
  for (const w of words) {
    const i = haystack.indexOf(w);
    if (i === -1) return -1;
    const inLabel = label.indexOf(w);
    total +=
      inLabel === 0
        ? 100
        : inLabel > 0 && /\W/.test(label[inLabel - 1])
          ? 60
          : inLabel > 0
            ? 30
            : 10;
  }
  return total;
}

interface PaletteProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export default function CommandPalette({ open, onOpenChange }: PaletteProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="palette-overlay" />
        {/* Radix unmounts the content when closed, so PaletteBody's query
            and selection start fresh on every open. */}
        <PaletteBody open={open} onOpenChange={onOpenChange} />
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function PaletteBody({ open, onOpenChange }: PaletteProps) {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const listRef = useRef<HTMLDivElement | null>(null);
  const { isPinned, toggle } = usePins();
  const { spec, refresh, isPending } = useTabRefresh();

  const { data: latest } = useQuery({
    queryKey: qk.fredLatest,
    queryFn: () => getFredLatest().then((r) => r.data as LatestRow[]),
    enabled: open,
    staleTime: 10 * 60_000,
  });

  const go = (to: string) => {
    onOpenChange(false);
    navigate(to);
  };

  const results: Item[] = useMemo(() => {
    const query = q.trim().toLowerCase();
    const words = query.split(/\s+/).filter(Boolean);

    const pages: Item[] = PAGES.filter(
      (p) => !(p.live && STATIC_MODE_ENABLED),
    ).map((p) => ({
      id: `page:${p.to}`,
      kind: "page",
      label: p.label,
      keywords: p.keywords,
      icon: <PanelTop size={13} />,
      run: () => go(p.to),
    }));

    if (words.length === 0) {
      const actions: Item[] =
        spec && !STATIC_MODE_ENABLED
          ? [
              {
                id: "action:refresh",
                kind: "action",
                label: isPending
                  ? "Refreshing…"
                  : `Refresh this tab — ${spec.shortLabel}`,
                icon: <RefreshCw size={13} />,
                run: () => {
                  onOpenChange(false);
                  if (!isPending) refresh();
                },
              },
            ]
          : [];
      return [...actions, ...pages.filter((p) => !p.label.includes("›"))];
    }

    const series: Item[] = (latest ?? [])
      // Forecast snapshots are internals of the Forecasts tab, not things to jump to.
      .filter((r) => !r.series_id.startsWith("MACRO_"))
      .map((r) => ({
        id: `series:${r.series_id}`,
        kind: "series",
        label: r.label,
        hint: r.series_id.replace(/^mkt_/, ""),
        keywords: `${r.series_id} ${r.category.replace(/_/g, " ")}`,
        icon: <LineChart size={13} />,
        run: () => go(r.route ?? "/macro"),
        seriesId: r.series_id,
      }));

    const ranked = [...pages, ...series]
      .map((it) => {
        const label = it.label.toLowerCase();
        const s = score(
          `${label} ${(it.keywords ?? "").toLowerCase()}`,
          label,
          words,
        );
        return { it, s: s < 0 ? s : s + (it.kind === "page" ? 25 : 0) };
      })
      .filter((x) => x.s >= 0)
      .sort((a, b) => b.s - a.s || a.it.label.length - b.it.label.length)
      .slice(0, MAX_RESULTS)
      .map((x) => x.it);

    // Free-text handoffs — always available, always last.
    const raw = q.trim();
    const handoffs: Item[] = [
      {
        id: "action:news",
        kind: "action",
        label: `Search news for “${raw}”`,
        hint: "FULL TEXT",
        icon: <Newspaper size={13} />,
        run: () => go(`/news?q=${encodeURIComponent(raw)}`),
      },
    ];
    if (!STATIC_MODE_ENABLED) {
      handoffs.push({
        id: "action:lookup",
        kind: "action",
        label: `Look up “${raw}” across BDC holdings, filings & news`,
        hint: "ENTITY",
        icon: <Building2 size={13} />,
        run: () => go(`/lookup?q=${encodeURIComponent(raw)}`),
      });
    }
    return [...ranked, ...handoffs];
    // `go` closes over navigate/onOpenChange, both stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, latest, spec, isPending]);

  const active = Math.min(sel, Math.max(0, results.length - 1));

  useEffect(() => {
    listRef.current
      ?.querySelector<HTMLElement>(`[data-idx="${active}"]`)
      ?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSel(Math.min(active + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSel(Math.max(active - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const it = results[active];
      if (!it) return;
      // Shift+Enter on a series pins it instead of navigating.
      if (e.shiftKey && it.seriesId && !STATIC_MODE_ENABLED)
        toggle(it.seriesId);
      else it.run();
    }
  };

  return (
    <Dialog.Content
      className="palette"
      onKeyDown={onKeyDown}
      aria-describedby={undefined}
    >
      <Dialog.Title
        style={{
          position: "absolute",
          width: 1,
          height: 1,
          overflow: "hidden",
          clip: "rect(0 0 0 0)",
        }}
      >
        Command palette
      </Dialog.Title>
      <div className="palette-input-row">
        <Search
          size={14}
          style={{ color: "var(--text-secondary)", flexShrink: 0 }}
        />
        <input
          className="palette-input"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setSel(0);
          }}
          placeholder="Jump to a tab or series, or search…"
          spellCheck={false}
          autoComplete="off"
          autoCapitalize="off"
          autoFocus
        />
        <span className="dim kbd-hint" style={{ fontSize: 10 }}>
          ESC
        </span>
      </div>

      <div className="palette-list" ref={listRef} role="listbox">
        {results.map((it, i) => {
          const pinned = it.seriesId ? isPinned(it.seriesId) : false;
          return (
            <div
              key={it.id}
              data-idx={i}
              role="option"
              aria-selected={i === active}
              className={`palette-item${i === active ? " active" : ""}`}
              onMouseMove={() => i !== active && setSel(i)}
              onClick={it.run}
            >
              <span
                style={{
                  color: "var(--text-secondary)",
                  display: "inline-flex",
                  flexShrink: 0,
                }}
              >
                {it.icon}
              </span>
              <span className="palette-label">{it.label}</span>
              {it.hint && (
                <span className="mono dim palette-hint">{it.hint}</span>
              )}
              {it.seriesId && !STATIC_MODE_ENABLED && (
                <button
                  className="palette-pin"
                  onClick={(e) => {
                    e.stopPropagation();
                    toggle(it.seriesId!);
                  }}
                  title={
                    pinned ? "Unpin from Home" : "Pin to Home (Shift+Enter)"
                  }
                  aria-label={pinned ? "Unpin from Home" : "Pin to Home"}
                  aria-pressed={pinned}
                  style={{
                    color: pinned ? "var(--text-accent)" : "var(--text-dim)",
                  }}
                >
                  <Pin size={12} fill={pinned ? "currentColor" : "none"} />
                </button>
              )}
              {i === active && (
                <CornerDownLeft
                  size={11}
                  className="kbd-hint"
                  style={{ color: "var(--text-dim)", flexShrink: 0 }}
                />
              )}
            </div>
          );
        })}
      </div>

      <div className="palette-footer kbd-hint">
        <span>↑↓ MOVE</span>
        <span>↵ OPEN</span>
        <span>⇧↵ PIN SERIES</span>
        <span>⌘K OR / TO OPEN</span>
      </div>
    </Dialog.Content>
  );
}
