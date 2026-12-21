// "Can I trust what I'm looking at?" — opened from the StatusBar DATA chip.
// Four sections: hand-offs from the sibling projects (checked against their
// contracts), datasets (table-level freshness measured from the data itself
// and from job_runs), series whose next release looks overdue, and the latest
// run of every scheduled job.

import * as Dialog from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import type { FreshnessReport } from '../../lib/api';
import { fmtRelative } from '../../lib/utils';

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  report: FreshnessReport | undefined;
}

const STATUS_COLOR: Record<string, string> = {
  fresh: 'var(--positive)',
  ok: 'var(--positive)',
  invalid: 'var(--negative)',
  success: 'var(--positive)',
  stale: 'var(--warning)',
  running: 'var(--neutral)',
  missing: 'var(--text-dim)',
  dead: 'var(--negative)',
  error: 'var(--negative)',
};

function Status({ value }: { value: string | null }) {
  const v = value ?? 'unknown';
  return <span style={{ color: STATUS_COLOR[v] ?? 'var(--text-secondary)' }}>[{v.toUpperCase()}]</span>;
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section style={{ marginBottom: 16 }}>
      <div
        className="muted"
        style={{ fontSize: 10, letterSpacing: '0.12em', textTransform: 'uppercase', marginBottom: 4 }}
      >
        {title}
      </div>
      <div className="table-scroll">{children}</div>
    </section>
  );
}

export default function DataHealthModal({ open, onOpenChange, report }: Props) {
  const datasets = report?.datasets ?? [];
  const handoffs = report?.handoffs ?? [];
  const overdue = (report?.series ?? []).filter((s) => s.status !== 'fresh');
  const jobs = [...(report?.jobs ?? [])].sort(
    (a, b) => Number(b.status === 'error') - Number(a.status === 'error') || a.job_id.localeCompare(b.job_id),
  );

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.6)', zIndex: 50 }} />
        <Dialog.Content
          aria-describedby={undefined}
          style={{
            position: 'fixed',
            top: '50%',
            left: '50%',
            transform: 'translate(-50%, -50%)',
            width: 'min(900px, 94vw)',
            maxHeight: '84dvh',
            overflow: 'auto',
            background: 'var(--bg-panel)',
            border: '1px solid var(--border-bright)',
            zIndex: 51,
          }}
        >
          <div className="panel-header" style={{ position: 'sticky', top: 0, zIndex: 1 }}>
            <span className="panel-title">Data Health</span>
            <Dialog.Close asChild>
              <button className="btn" style={{ padding: '2px 6px' }} aria-label="Close">
                <X size={12} />
              </button>
            </Dialog.Close>
          </div>
          <Dialog.Title style={{ position: 'absolute', width: 1, height: 1, overflow: 'hidden', clip: 'rect(0 0 0 0)' }}>
            Data Health
          </Dialog.Title>

          <div style={{ padding: 10 }}>
            {handoffs.length > 0 && (
              <Section title="Hand-offs — the data service, its store and the sibling projects’ files, checked against their contracts">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Hand-off</th>
                      <th>From → to</th>
                      <th>Generated</th>
                      <th>Schema</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {handoffs.map((h) => (
                      <tr key={h.name}>
                        <td style={{ whiteSpace: 'normal' }}>
                          {h.label}
                          {h.path && <div className="dim mono" style={{ fontSize: 10 }}>{h.path}</div>}
                          {h.problems.slice(0, 4).map((p) => (
                            <div key={p} style={{ fontSize: 10, color: 'var(--negative)' }}>! {p}</div>
                          ))}
                          {h.problems.length > 4 && (
                            <div className="muted" style={{ fontSize: 10 }}>… {h.problems.length - 4} more</div>
                          )}
                        </td>
                        <td className="muted">
                          {h.producer} → {(h.consumers ?? []).join(', ')}
                        </td>
                        <td className="mono">
                          {h.generated ?? '—'}
                          {h.age_days != null && (
                            <span className="dim">
                              {' '}· {h.age_days}d{h.max_age_days != null ? ` / ${h.max_age_days}d` : ''}
                            </span>
                          )}
                        </td>
                        <td className="mono muted">{h.schema ?? '—'}</td>
                        <td title={h.cadence}><Status value={h.status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Section>
            )}

            {datasets.length > 0 && (
              <Section title="Datasets — newest record & last successful pull">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Dataset</th>
                      <th className="num">Rows</th>
                      <th>Newest record</th>
                      <th>Last pull OK</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {datasets.map((d) => (
                      <tr key={d.key}>
                        <td style={{ whiteSpace: 'normal' }}>
                          {d.label}
                          {d.note && (
                            <div className="muted" style={{ fontSize: 10 }}>{d.note}</div>
                          )}
                        </td>
                        <td className="num mono">{d.rows.toLocaleString()}</td>
                        <td className="mono">
                          {d.latest_record ? d.latest_record.slice(0, 10) : '—'}
                          {d.days_since != null && <span className="dim"> · {d.days_since}d</span>}
                        </td>
                        <td className="muted">
                          {d.manual ? 'manual' : d.last_pull_ok ? fmtRelative(d.last_pull_ok.replace(/Z?$/, 'Z')) : 'never'}
                        </td>
                        <td><Status value={d.status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Section>
            )}

            <Section title={`Series with an overdue release — ${overdue.length}`}>
              {overdue.length === 0 ? (
                <div className="muted" style={{ fontSize: 12 }}>Every configured series is within its expected cadence.</div>
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Series</th>
                      <th>Cadence</th>
                      <th>Latest</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overdue.map((s) => (
                      <tr key={s.series_id}>
                        <td style={{ whiteSpace: 'normal' }}>
                          {s.label ?? s.series_id} <span className="dim mono">{s.series_id}</span>
                        </td>
                        <td className="muted">{s.frequency}</td>
                        <td className="mono">
                          {s.latest_date ?? '—'}
                          {s.days_since != null && <span className="dim"> · {s.days_since}d</span>}
                        </td>
                        <td><Status value={s.status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Section>

            <Section title="Scheduled jobs — latest run">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Job</th>
                    <th>Ran</th>
                    <th className="num">Rows</th>
                    <th className="num">Took</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {jobs.map((j) => (
                    <tr key={j.job_id}>
                      <td style={{ whiteSpace: 'normal' }}>
                        {j.job_id}
                        {j.error && (
                          <div style={{ fontSize: 10, color: 'var(--negative)' }}>{j.error.split('\n')[0]}</div>
                        )}
                      </td>
                      <td className="muted">
                        {j.hours_since == null
                          ? '—'
                          : j.hours_since < 1
                            ? `${Math.round(j.hours_since * 60)}m ago`
                            : j.hours_since < 48
                              ? `${j.hours_since.toFixed(1)}h ago`
                              : `${Math.round(j.hours_since / 24)}d ago`}
                      </td>
                      <td className="num mono">{j.rows_ingested?.toLocaleString() ?? '—'}</td>
                      <td className="num mono">
                        {j.duration_ms == null ? '—' : `${(j.duration_ms / 1000).toFixed(1)}s`}
                      </td>
                      <td><Status value={j.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Section>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
