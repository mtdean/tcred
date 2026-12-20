// Desk memos under a digest or briefing: each specialist desk's call, its
// key points with evidence (checked against the database by code), plus the
// evaluator's conflicts and desk grades. Fed by a desk run (data/desk_engine.py).

import { useState } from 'react';
import type { DeskChecks, DeskEvaluation, DeskMemoEntry } from '../../lib/types';

const STANCE_COLOR: Record<string, string> = {
  improving: 'var(--positive)',
  stable: 'var(--text-secondary)',
  deteriorating: 'var(--negative)',
  mixed: 'var(--warning)',
};
const GRADE_COLOR: Record<string, string> = {
  strong: 'var(--positive)',
  adequate: 'var(--text-secondary)',
  weak: 'var(--warning)',
};

function CheckBadge({ checks }: { checks: DeskChecks | null }) {
  if (!checks) return null;
  const bad = checks.mismatch + checks.unknown_series;
  const title = [
    `${checks.verified} cited numbers verified against the database`,
    checks.mismatch ? `${checks.mismatch} mismatched` : '',
    checks.unknown_series ? `${checks.unknown_series} unknown series` : '',
    checks.unverifiable ? `${checks.unverifiable} from news/deals (not checkable)` : '',
    ...checks.issues.map((i) =>
      i.problem ? `• ${i.series_id}: ${i.problem}` : `• ${i.series_id} ${i.kind}: cited ${i.cited}, actual ${i.actual}`,
    ),
  ].filter(Boolean).join('\n');
  return (
    <span className="mono" title={title} style={{ fontSize: 9, color: bad ? 'var(--warning)' : 'var(--positive)' }}>
      ✓{checks.verified}{bad ? ` ✗${bad}` : ''}
    </span>
  );
}

function MemoCard({ m, grade }: { m: DeskMemoEntry; grade?: { grade: string; note: string } }) {
  const [open, setOpen] = useState(false);
  const memo = m.memo;
  const dim = m.status !== 'ok';
  return (
    <div style={{ border: '1px solid var(--border)', padding: '6px 8px', opacity: dim ? 0.6 : 1 }}>
      <div
        onClick={() => memo && setOpen((o) => !o)}
        style={{ display: 'flex', gap: 8, alignItems: 'baseline', cursor: memo ? 'pointer' : 'default', flexWrap: 'wrap' }}
      >
        <span className="mono" style={{ fontSize: 10, letterSpacing: '0.06em', minWidth: 120 }}>
          {memo ? (open ? '▾ ' : '▸ ') : '  '}{m.name.toUpperCase()}
        </span>
        {memo && (
          <>
            <span className="mono" style={{ fontSize: 9, color: STANCE_COLOR[memo.stance] }}>
              {memo.stance.toUpperCase()}
            </span>
            <span className="mono dim" style={{ fontSize: 9 }}>{memo.conviction.toUpperCase()} CONVICTION</span>
            <CheckBadge checks={m.checks} />
            {grade && (
              <span className="mono" title={grade.note} style={{ fontSize: 9, color: GRADE_COLOR[grade.grade] }}>
                GRADE {grade.grade.toUpperCase()}
              </span>
            )}
          </>
        )}
        {m.status === 'quiet' && <span className="mono dim" style={{ fontSize: 9 }}>QUIET — NOTHING NEW</span>}
        {m.status === 'error' && (
          <span className="mono" style={{ fontSize: 9, color: 'var(--warning)' }} title={m.error ?? ''}>FAILED</span>
        )}
      </div>
      {memo && <div style={{ fontSize: 12, marginTop: 4 }}>{memo.headline}</div>}
      {memo && open && (
        <div style={{ fontSize: 12, marginTop: 6, lineHeight: 1.5 }}>
          <div className="muted" style={{ marginBottom: 6 }}>{memo.summary}</div>
          {memo.key_points.map((k, i) => (
            <div key={i} style={{ marginBottom: 6 }}>
              <span className="mono" style={{ fontSize: 9, color: k.importance === 'high' ? 'var(--text-accent)' : 'var(--text-dim)', marginRight: 6 }}>
                {k.importance.toUpperCase()}
              </span>
              {k.point}
              {k.evidence.length > 0 && (
                <div className="mono dim" style={{ fontSize: 10, marginLeft: 12 }}>
                  {k.evidence.map((e, j) => (
                    <span key={j} style={{ marginRight: 10 }} title={e.note}>
                      {e.series_id || e.note.slice(0, 40)}
                      {e.value != null ? ` ${e.kind === 'level' ? '' : e.kind.replace('_', ' ') + ' '}${e.value}` : ''}
                      {e.date ? ` (${e.date})` : ''}
                    </span>
                  ))}
                </div>
              )}
            </div>
          ))}
          {memo.questions_for_other_desks.length > 0 && (
            <div className="dim" style={{ fontSize: 11 }}>
              Asks: {memo.questions_for_other_desks.map((q) => `${q.desk} — ${q.question}`).join(' · ')}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function DeskMemos({
  memos,
  evaluation,
}: {
  memos: DeskMemoEntry[];
  evaluation?: Pick<DeskEvaluation, 'conflicts' | 'desk_grades'> | null;
}) {
  const grades = new Map((evaluation?.desk_grades ?? []).map((g) => [g.desk, g]));
  const conflicts = evaluation?.conflicts ?? [];
  return (
    <div>
      <div className="muted" style={{ fontSize: 10, marginBottom: 6, letterSpacing: 1 }}>
        DESK VIEWS · CLICK A DESK FOR ITS KEY POINTS · ✓ = CITED NUMBERS VERIFIED AGAINST THE DATABASE
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        {memos.map((m) => <MemoCard key={m.desk} m={m} grade={grades.get(m.desk)} />)}
      </div>
      {conflicts.length > 0 && (
        <div style={{ marginTop: 10 }}>
          <div className="muted" style={{ fontSize: 10, marginBottom: 4, letterSpacing: 1 }}>WHERE THE DESKS DISAGREE</div>
          {conflicts.map((c, i) => (
            <div key={i} style={{ fontSize: 12, marginBottom: 6 }}>
              <span className="mono" style={{ fontSize: 9, color: 'var(--warning)', marginRight: 6 }}>
                {c.desks.join(' × ').toUpperCase()}
              </span>
              {c.issue} <span className="muted">— {c.assessment}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
