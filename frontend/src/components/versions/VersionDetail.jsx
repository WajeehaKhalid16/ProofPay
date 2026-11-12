import { useState } from 'react'
import { approveVersion, getVersion } from '../../api/versions.js'
import { useAsync } from '../../hooks/useAsync.js'
import { formatDateTime, formatMoney } from '../../lib/format.js'
import { diffTerms } from '../../lib/versionDiff.js'
import { ErrorNotice, Loading } from '../common/States.jsx'

// Read-only view of one frozen version. Nothing here can edit it.
export default function VersionDetail({ projectId, versionNo, previous, session, onApproved, onNewDraft }) {
  const detail = useAsync((signal) => getVersion(projectId, versionNo, { signal }), [projectId, versionNo])
  const prev = useAsync(
    (signal) => (previous ? getVersion(projectId, previous, { signal }) : Promise.resolve(null)),
    [projectId, previous],
  )
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [showJson, setShowJson] = useState(false)

  if (detail.loading && !detail.data) return <div className="version-detail"><Loading label="Loading version…" /></div>
  if (detail.error) return <div className="version-detail"><ErrorNotice error={detail.error} onRetry={detail.reload} /></div>
  const v = detail.data
  const terms = v.snapshot.terms
  const changes = prev.data ? diffTerms(prev.data.snapshot.terms, terms) : null

  async function approve() {
    setBusy(true)
    setError(null)
    try {
      // Sends the hash this person was shown; the server compares it with the stored one.
      detail.setData(await approveVersion(projectId, v.version_no, v.content_hash))
      setConfirming(false)
      onApproved?.()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="version-detail">
      <p className="version-detail__frozen">Frozen version · read-only · frozen by {v.frozen_by_name} from draft revision {v.frozen_from_draft_revision}</p>

      <dl className="snapshot">
        <div><dt>Title</dt><dd>{terms.title}</dd></div>
        <div><dt>Scope</dt><dd>{terms.scope}</dd></div>
        <div><dt>Deliverables</dt><dd>{terms.deliverables.join('; ')}</dd></div>
        <div><dt>Total</dt><dd className="snapshot__money">{formatMoney(terms.total_amount, terms.currency)}</dd></div>
        <div><dt>Revisions</dt><dd>{terms.revision_allowance ?? '—'}</dd></div>
        <div><dt>Additional terms</dt><dd>{terms.additional_terms || '—'}</dd></div>
      </dl>
      <table className="snapshot-milestones">
        <thead><tr><th>#</th><th>Milestone</th><th>Description</th><th className="num">Amount</th></tr></thead>
        <tbody>
          {terms.milestones.map((m, i) => (
            <tr key={m.milestone_id}><td>{i + 1}</td><td>{m.name}</td><td>{m.description || '—'}</td><td className="num">{formatMoney(m.amount, terms.currency)}</td></tr>
          ))}
        </tbody>
      </table>

      <dl className="hashes">
        <div><dt>SHA-256</dt><dd><code>{v.content_hash}</code></dd></div>
        <div><dt>Previous</dt><dd><code>{v.previous_hash}</code>{v.version_no === 1 && <span className="muted"> (genesis)</span>}</dd></div>
      </dl>

      <div className="approvals">
        <p className="approvals__title">Approvals</p>
        <ul>
          {['freelancer', 'client'].map((role) => {
            const a = v.approvals.find((x) => x.role === role)
            return (
              <li key={role} className={a ? 'is-approved' : ''}>
                <span className={`role-badge role-badge--${role}`}>{role}</span>{' '}
                {a ? <>Approved by {a.participant_name} on {formatDateTime(a.created_at)}</> : <span className="muted">Not approved</span>}
              </li>
            )
          })}
        </ul>
      </div>

      {v.can_approve && !confirming && (
        <button type="button" className="button" onClick={() => setConfirming(true)}>
          Approve version {v.version_no} as {session.role}…
        </button>
      )}
      {!v.can_approve && v.approve_blocked_reason && <p className="muted">{v.approve_blocked_reason}</p>}
      {confirming && (
        <div className="notice notice--warn" role="alertdialog" aria-labelledby={`approve-${v.version_no}`}>
          <p className="notice__title" id={`approve-${v.version_no}`}>
            Approve version {v.version_no} as {session.displayName} ({session.role})?
          </p>
          <p className="notice__text">
            You approve exactly these terms, total {formatMoney(terms.total_amount, terms.currency)}, hash <code>{v.content_hash.slice(0, 16)}…</code>.
            Approvals cannot be edited or withdrawn. Any change needs a new version and new approvals from both parties.
          </p>
          <div className="form__buttons">
            <button type="button" className="button button--ghost" onClick={() => setConfirming(false)} disabled={busy}>Cancel</button>
            <button type="button" className="button" onClick={approve} disabled={busy}>{busy ? 'Approving…' : 'Approve'}</button>
          </div>
        </div>
      )}
      {error && <p className="form__error" role="alert">{error.message}</p>}

      {previous && (
        <div className="diff">
          <p className="approvals__title">Changes since version {previous}</p>
          {prev.loading && <Loading label="Comparing…" />}
          {changes && changes.length === 0 && <p className="muted">No term changes.</p>}
          {changes && changes.length > 0 && (
            <table className="diff__table">
              <thead><tr><th>Field</th><th>v{previous}</th><th>v{v.version_no}</th></tr></thead>
              <tbody>
                {changes.map((c) => (
                  <tr key={c.field}><td>{c.field}</td><td className="diff__before">{c.before}</td><td className="diff__after">{c.after}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      <div className="form__buttons version-detail__actions">
        <button type="button" className="button button--secondary" onClick={onNewDraft}>Start new draft from this version…</button>
        <button type="button" className="button button--ghost" onClick={() => setShowJson((s) => !s)}>
          {showJson ? 'Hide' : 'Show'} canonical JSON
        </button>
      </div>
      {showJson && <pre className="canonical-json">{v.canonical_json}</pre>}
    </div>
  )
}
