import { useState } from 'react'
import { getDraft } from '../../api/drafts.js'
import { agreementStatus, draftFromVersion, listVersions, verifyChain } from '../../api/versions.js'
import { useAsync } from '../../hooks/useAsync.js'
import { formatDateTime, formatMoney } from '../../lib/format.js'
import { STATUS_LABELS, shortHash } from '../../lib/versionDiff.js'
import { EmptyState, ErrorNotice, Loading } from '../common/States.jsx'
import VersionDetail from './VersionDetail.jsx'

const STATE_TEXT = {
  draft_only: 'No agreement yet',
  awaiting_approvals: 'Awaiting approvals',
  partially_approved: 'Partially approved',
  fully_approved: 'Fully approved',
}

export default function VersionsPanel({ projectId, session, refreshKey, onDraftReplaced, onChanged }) {
  const data = useAsync(
    (signal) =>
      Promise.all([
        agreementStatus(projectId, { signal }),
        listVersions(projectId, { signal }),
        verifyChain(projectId, { signal }),
      ]).then(([status, versions, chain]) => ({ status, versions, chain })),
    [projectId, refreshKey],
  )
  const [selected, setSelected] = useState(null)
  const [message, setMessage] = useState(null)

  async function newDraftFrom(versionNo) {
    if (!window.confirm(`Replace the editable draft with the terms of version ${versionNo}? Unsaved editor changes will be lost. Version ${versionNo} itself does not change.`)) {
      return
    }
    setMessage(null)
    try {
      const current = await getDraft(projectId)
      if (!current) throw new Error('There is no draft to replace.')
      await draftFromVersion(projectId, versionNo, current.revision)
      setMessage({ ok: true, text: `The draft now contains the terms of version ${versionNo}. Edit it and freeze a new version.` })
      onDraftReplaced?.()
    } catch (err) {
      setMessage({ ok: false, text: err.message })
    }
  }

  if (data.loading && !data.data) return <section className="card"><Loading label="Loading agreement versions…" /></section>
  if (data.error) return <section className="card"><ErrorNotice error={data.error} onRetry={data.reload} title="Could not load agreement versions" /></section>
  const { status, versions, chain } = data.data

  return (
    <section className="card" aria-labelledby="versions-title">
      <div className="card__head">
        <h2 id="versions-title" className="card__title">Agreement versions</h2>
        <span className={`state-badge state-badge--${status.state}`}>{STATE_TEXT[status.state]}</span>
      </div>
      <p className="card__text card__text--spaced">{status.explanation}</p>

      <ChainStatus chain={chain} />

      {message && <p className={`notice ${message.ok ? 'notice--ok' : 'notice--error'}`} role="status">{message.text}</p>}

      {versions.length === 0 ? (
        <EmptyState title="No frozen versions yet">
          Complete the draft below and freeze it. Both parties then approve that exact version.
        </EmptyState>
      ) : (
        <ol className="versions">
          {[...versions].reverse().map((v) => (
            <li key={v.version_no} className={`versions__item${selected === v.version_no ? ' is-open' : ''}`}>
              <button type="button" className="versions__row" onClick={() => setSelected(selected === v.version_no ? null : v.version_no)} aria-expanded={selected === v.version_no}>
                <span className="versions__no">v{v.version_no}</span>
                <span className={`status-chip status-chip--${v.status}`}>{STATUS_LABELS[v.status]}</span>
                <span className="versions__total">{formatMoney(v.total_amount, v.currency)}</span>
                <span className="versions__roles">
                  {['freelancer', 'client'].map((r) => (
                    <span key={r} className={`approval-dot${v.approved_roles.includes(r) ? ' is-approved' : ''}`} title={`${r}: ${v.approved_roles.includes(r) ? 'approved' : 'not approved'}`}>
                      {r === 'freelancer' ? 'F' : 'C'}
                    </span>
                  ))}
                </span>
                <span className="versions__meta">
                  {formatDateTime(v.created_at)} · <code>{shortHash(v.content_hash)}</code>
                </span>
              </button>
              {selected === v.version_no && (
                <VersionDetail
                  projectId={projectId}
                  versionNo={v.version_no}
                  previous={versions.find((p) => p.version_no === v.version_no - 1) ? v.version_no - 1 : null}
                  session={session}
                  onApproved={onChanged}
                  onNewDraft={() => newDraftFrom(v.version_no)}
                />
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

function ChainStatus({ chain }) {
  if (chain.status === 'empty') {
    return <p className="chain chain--empty">Hash chain: no versions yet.</p>
  }
  if (chain.status === 'verified') {
    return (
      <p className="chain chain--ok" title={chain.explanation}>
        Hash chain verified: {chain.versions_checked} version(s) recomputed, head <code>{shortHash(chain.head_hash)}</code>. Tamper-evident, not a blockchain.
      </p>
    )
  }
  return (
    <div className="chain chain--bad" role="alert">
      <p><strong>Hash chain invalid.</strong> Stored versions do not match their hashes. Do not rely on them.</p>
      <ul className="issue-list">
        {chain.problems.map((p, i) => (
          <li key={i}>
            <span className="issue-list__code">{p.code}</span> {p.version_no ? `v${p.version_no}: ` : ''}{p.message}
          </li>
        ))}
      </ul>
    </div>
  )
}
