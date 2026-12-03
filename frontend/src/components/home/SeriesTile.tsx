// One series at a glance: label, latest value, the move, how unusual the move
// is (σ vs its own history), a sparkline, and a pin toggle. The whole tile
// links to the tab where the series is charted.
//
// Moves are NOT colored green/red: whether "up" is good depends on the series
// (spreads wider = bad, payrolls higher = good), so direction is shown with an
// arrow and only the *size* of the surprise gets emphasis.

import { useNavigate } from 'react-router-dom';
import { Pin } from 'lucide-react';
import { STATIC_MODE_ENABLED } from '../../lib/staticMode';
import { fmtSeriesChange, fmtSeriesValue, fmtSigma } from '../../lib/seriesFormat';
import { fmtDate } from '../../lib/utils';
import type { MetricPoint, SeriesSummary } from '../../lib/types';

function MiniSpark({ data, width = 64, height = 22 }: { data: MetricPoint[]; width?: number; height?: number }) {
  const vals = data.map((d) => d.value).filter((v): v is number => v != null);
  if (vals.length < 2) return <span style={{ width, height, display: 'inline-block' }} />;
  const min = Math.min(...vals);
  const span = Math.max(...vals) - min || 1;
  const pts = vals
    .map((v, i) => `${((i / (vals.length - 1)) * width).toFixed(1)},${(height - 2 - ((v - min) / span) * (height - 4)).toFixed(1)}`)
    .join(' ');
  return (
    <svg width={width} height={height} aria-hidden style={{ flexShrink: 0 }}>
      <polyline points={pts} fill="none" stroke="var(--chart-secondary)" strokeWidth={1.2} />
    </svg>
  );
}

interface Props {
  s: SeriesSummary;
  pinned: boolean;
  onTogglePin: (id: string) => void;
}

export default function SeriesTile({ s, pinned, onTogglePin }: Props) {
  const navigate = useNavigate();
  const sigma = fmtSigma(s.z);
  const big = s.z != null && Math.abs(s.z) >= 2;
  const arrow = s.change == null || s.change === 0 ? '' : s.change > 0 ? '▲' : '▼';
  const extreme = s.percentile_5y != null && (s.percentile_5y >= 90 || s.percentile_5y <= 10);

  return (
    <div
      role="link"
      tabIndex={0}
      onClick={() => navigate(s.route)}
      onKeyDown={(e) => e.key === 'Enter' && navigate(s.route)}
      title={`${s.label} (${s.series_id}) · ${fmtDate(s.date)}${
        s.prev_date ? ` vs ${fmtDate(s.prev_date)}` : ''
      } — open its tab`}
      style={{
        border: `1px solid ${big ? 'var(--border-bright)' : 'var(--border)'}`,
        background: 'var(--bg-panel-alt)',
        padding: '7px 9px',
        cursor: 'pointer',
        minWidth: 0,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
        <span
          className="muted"
          style={{
            fontSize: 10,
            letterSpacing: '0.04em',
            flex: 1,
            minWidth: 0,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {s.label}
        </span>
        {!STATIC_MODE_ENABLED && (
          <button
            onClick={(e) => {
              e.stopPropagation();
              onTogglePin(s.series_id);
            }}
            title={pinned ? 'Unpin from Home' : 'Pin to Home'}
            aria-label={pinned ? 'Unpin from Home' : 'Pin to Home'}
            aria-pressed={pinned}
            style={{
              background: 'transparent',
              border: 'none',
              padding: 4,
              margin: -4,
              cursor: 'pointer',
              display: 'inline-flex',
              color: pinned ? 'var(--text-accent)' : 'var(--text-dim)',
            }}
          >
            <Pin size={11} fill={pinned ? 'currentColor' : 'none'} />
          </button>
        )}
      </div>

      <div style={{ display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between', gap: 8, marginTop: 3 }}>
        <div style={{ minWidth: 0 }}>
          <div className="mono" style={{ fontSize: 15, color: 'var(--text-primary)', lineHeight: 1.2 }}>
            {fmtSeriesValue(s)}
          </div>
          <div className="mono" style={{ fontSize: 11, marginTop: 2, whiteSpace: 'nowrap' }}>
            <span style={{ color: big ? 'var(--text-accent)' : 'var(--text-primary)' }}>
              {arrow} {fmtSeriesChange(s)}
            </span>
            {sigma && (
              <span
                style={{ color: big ? 'var(--warning)' : 'var(--text-dim)' }}
                title="Size of this move in standard deviations of the series' own past moves"
              >
                {' '}· {sigma}
              </span>
            )}
          </div>
        </div>
        <MiniSpark data={s.spark} />
      </div>

      <div className="dim" style={{ fontSize: 9, marginTop: 3, letterSpacing: '0.04em', whiteSpace: 'nowrap' }}>
        {fmtDate(s.date)}
        {s.percentile_5y != null && (
          <span style={{ color: extreme ? 'var(--warning)' : undefined }}>
            {' '}· {s.percentile_5y.toFixed(0)}P OF 5Y
          </span>
        )}
      </div>
    </div>
  );
}
