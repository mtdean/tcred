// Formatting for SeriesSummary rows (Home "what changed" + pinned tiles).
// The backend tags each series with how its move should be phrased:
//   'bp'  — the value is in percent (yields, spreads): show the move in bp
//   'pct' — a price or level: show the % change
//   'abs' — everything else: show the raw difference

import type { SeriesSummary } from './types';

function adaptive(v: number): string {
  const a = Math.abs(v);
  if (a >= 10_000) return v.toLocaleString('en-US', { maximumFractionDigits: 0 });
  if (a >= 100) return v.toLocaleString('en-US', { maximumFractionDigits: 1 });
  if (a >= 1) return v.toFixed(2);
  return v.toFixed(3);
}

export function fmtSeriesValue(s: SeriesSummary): string {
  return s.change_kind === 'bp' ? `${s.value.toFixed(2)}%` : adaptive(s.value);
}

export function fmtSeriesChange(s: SeriesSummary): string {
  if (s.change == null) return '—';
  const sign = s.change > 0 ? '+' : s.change < 0 ? '−' : '';
  if (s.change_kind === 'bp') {
    const bp = Math.abs(s.change) * 100;
    return `${sign}${bp >= 10 ? bp.toFixed(0) : bp.toFixed(1)}bp`;
  }
  if (s.change_kind === 'pct' && s.pct_change != null) {
    return `${sign}${Math.abs(s.pct_change).toFixed(2)}%`;
  }
  return `${sign}${adaptive(Math.abs(s.change))}`;
}

// "2.4σ" — how unusual the latest move is against the series' own history.
export function fmtSigma(z: number | null): string | null {
  return z == null ? null : `${Math.abs(z).toFixed(1)}σ`;
}
