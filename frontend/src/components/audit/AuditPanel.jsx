import { useEffect, useState } from 'react'
import { decisionsForVersion, downloadExport, getTimeline } from '../../api/audit.js'
import { listDecisions } from '../../api/payments.js'
import { getVersion, listVersions, verifyChain } from '../../api/versions.js'
import { useAsync } from '../../hooks/useAsync.js'
import { SOURCE_LABELS, triggerDownload, versionBadges } from '../../lib/audit.js'
import { formatDateTime, formatMoney } from '../../lib/format.js'
import { STATUS_LABELS, shortHash } from '../../lib/versionDiff.js'
import { EmptyState, ErrorNotice, Loading } from '../common/States.jsx'
import DecisionAuditDetail from './DecisionAuditDetail.jsx'

function scrollTo(id) {
  setTimeout(() => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50)
}

function VersionDecisions({ projectId, versionNo, onOpenDecision }) {
  const list = useAsync(() => decisionsForVersion(projectId, versionNo), [projectId, versionNo])
  if (list.loading && !list.data) return <Loading label="Loading decisions…" />
  if (list.error) return <ErrorNotice error={list.error} onRetry={list.reload} />
  if (!list.data.length) return <p className="muted">No invoice request has been decided under this version.</p>
  return (
    <ul className="audit-links">
      {list.data.map((d) => (
        <li key={d.id}>
          <button type="button" className="link-button" onClick={() => onOpenDecision(d.id)}>
            {d.decision} · {d.amount ? formatMoney(d.amount, d.currency) : 'invalid'} · {d.reason_code}
          </button>{' '}
          <span className="muted">{formatDateTime(d.created_at)}</span>
        </li>
      ))}
    </ul>
  )
}

export default function AuditPanel({ projectId, focusDecisionId }) {
  const verification = useAsync(
    (signal) =>
      Promise.all([verifyChain(projectId, { signal }), listVersions(projectId, { signal })]).then(async ([chain, list]) => {
        const details = await Promise.all(list.map((v) => getVersion(projectId, v.version_no, { signal })))
        const approvedNos = list.filter((v) => v.status === 'fully_approved' || (v.status === 'superseded' && v.approved_roles.length === 2)).map((v) => v.version_no)
        const latestApproved = list.filter((v) => v.status === 'fully_approved').map((v) => v.version_no).pop() ?? null
        const latestFrozen = list.length ? list[list.length - 1].version_no : null
        return {
          chain,
          versions: details.map((d) => ({ ...d, is_latest_frozen: d.version_no === latestFrozen, is_latest_fully_approved: d.version_no === latestApproved, was_fully_approved: approvedNos.includes(d.version_no) })),
        }
      }),
    [projectId],
  )
  const decisions = useAsync((signal) => listDecisions(projectId, { signal }), [projectId])
  const [openVersion, setOpenVersion] = useState(null)
  const [openDecision, setOpenDecision] = useState(focusDecisionId ?? null)
  const [events, setEvents] = useState([])
  const [timelineMeta, setTimelineMeta] = useState(null)
  const [timelineError, setTimelineError] = useState(null)
  const [loadingTimeline, setLoadingTimeline] = useState(false)
  const [exportState, setExportState] = useState(null)

  async function loadTimeline(offset = 0) {
    setLoadingTimeline(true)
    setTimelineError(null)
    try {
      const page = await getTimeline(projectId, offset, 50)
      setEvents((prev) => (offset === 0 ? page.events : [...prev, ...page.events]))
      setTimelineMeta(page)
    } catch (err) {
      setTimelineError(err)
    } finally {
      setLoadingTimeline(false)
    }
  }

  useEffect(() => {
    loadTimeline(0)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId])

  useEffect(() => {
    if (focusDecisionId) {
      setOpenDecision(focusDecisionId)
      scrollTo(`audit-d-${focusDecisionId}`)
    }
  }, [focusDecisionId])

  const showVersion = (n) => {
    setOpenVersion(n)
    scrollTo(`audit-v-${n}`)
  }
  const showDecision = (id) => {
    setOpenDecision(id)
    scrollTo(`audit-d-${id}`)
  }

  async function exportFile(format, table) {
    setExportState({ busy: `${format}-${table}` })
    try {
      const file = await downloadExport(projectId, format, table)
      triggerDownload(file)
      setExportState({ done: file.filename, sha256: file.sha256 })
    } catch (err) {
      setExportState({ error: err.message })
    }
  }

  return (
    <div className="stack">
      <section className="card" aria-labelledby="verify-title">
        <div className="card__head">
          <h2 id="verify-title" className="card__title">Agreement verification</h2>
          <span className="badge">From the backend’s chain check</span>
        </div>
        {verification.loading && !verification.data && <Loading label="Verifying the hash chain…" />}
        {verification.error && <ErrorNotice error={verification.error} onRetry={verification.reload} title="Could not verify" />}
        {verification.data && (
          <>
            {verification.data.chain.status === 'verified' && (
              <p className="chain chain--ok">
                Chain verified just now: {verification.data.chain.versions_checked} version(s) recomputed, head <code>{shortHash(verification.data.chain.head_hash)}</code>.
              </p>
            )}
            {verification.data.chain.status === 'empty' && <p className="chain chain--empty">No frozen versions yet, so there is nothing to verify.</p>}
            {verification.data.chain.status === 'invalid' && (
              <div className="chain chain--bad" role="alert">
                <p><strong>Chain invalid.</strong> Stored versions do not match their hashes.</p>
                <ul className="issue-list">{verification.data.chain.problems.map((p, i) => <li key={i}><span className="issue-list__code">{p.code}</span> {p.version_no ? `v${p.version_no}: ` : ''}{p.message}</li>)}</ul>
              </div>
            )}
            <p className="muted">{verification.data.chain.explanation}</p>
            <button type="button" className="button button--ghost" onClick={verification.reload}>Verify again</button>

            {verification.data.versions.length > 0 && (
              <ol className="audit-versions">
                {verification.data.versions.map((v) => (
                  <li key={v.version_no} id={`audit-v-${v.version_no}`} className={`audit-version${openVersion === v.version_no ? ' is-open' : ''}`}>
                    <div className="audit-version__head">
                      <strong>Version {v.version_no}</strong>
                      <span className={`status-chip status-chip--${v.status}`}>{STATUS_LABELS[v.status]}</span>
                      {versionBadges(v).map((b) => <span key={b.key} className={`ver-badge ver-badge--${b.key}`}>{b.text}</span>)}
                    </div>
                    <dl className="hashes">
                      <div><dt>Frozen</dt><dd>{formatDateTime(v.created_at)} by {v.frozen_by_name} (draft revision {v.frozen_from_draft_revision})</dd></div>
                      <div><dt>Terms</dt><dd>{formatMoney(v.total_amount, v.currency)} · {v.snapshot.terms.milestones.length} milestone(s)</dd></div>
                      <div><dt>Hash</dt><dd><code>{v.content_hash}</code></dd></div>
                      <div>
                        <dt>Previous</dt>
                        <dd>
                          <code>{v.previous_hash}</code>{' '}
                          {v.version_no === 1 ? <span className="muted">(genesis)</span> : <button type="button" className="link-button" onClick={() => showVersion(v.version_no - 1)}>= hash of v{v.version_no - 1}</button>}
                        </dd>
                      </div>
                      <div>
                        <dt>Approvals</dt>
                        <dd>
                          {['freelancer', 'client'].map((role) => {
                            const a = v.approvals.find((x) => x.role === role)
                            return <div key={role}><span className={`role-badge role-badge--${role}`}>{role}</span> {a ? `${a.participant_name} · ${formatDateTime(a.created_at)}` : <span className="muted">not approved</span>}</div>
                          })}
                        </dd>
                      </div>
                    </dl>
                    <button type="button" className="button button--secondary" onClick={() => setOpenVersion(openVersion === v.version_no ? null : v.version_no)}>
                      {openVersion === v.version_no ? 'Hide invoice decisions' : 'Invoice decisions under this version'}
                    </button>
                    {openVersion === v.version_no && <VersionDecisions projectId={projectId} versionNo={v.version_no} onOpenDecision={showDecision} />}
                  </li>
                ))}
              </ol>
            )}
          </>
        )}
      </section>

      <section className="card" aria-labelledby="decisions-audit-title">
        <div className="card__head">
          <h2 id="decisions-audit-title" className="card__title">Payment decision audit</h2>
          <span className="badge">Append-only records</span>
        </div>
        {decisions.loading && !decisions.data && <Loading label="Loading decisions…" />}
        {decisions.error && <ErrorNotice error={decisions.error} onRetry={decisions.reload} />}
        {decisions.data && decisions.data.length === 0 && <EmptyState title="No invoice requests yet">Every request, allowed or blocked, will appear here.</EmptyState>}
        {decisions.data && decisions.data.length > 0 && (
          <ul className="audit-decisions">
            {decisions.data.map((d) => (
              <li key={d.id} id={`audit-d-${d.id}`} className={`audit-decision audit-decision--${d.decision.toLowerCase()}`}>
                <button type="button" className="audit-decision__row" onClick={() => setOpenDecision(openDecision === d.id ? null : d.id)} aria-expanded={openDecision === d.id}>
                  <span className={`decision__chip decision__chip--${d.decision === 'ALLOW' ? 'allow' : 'block'}`}>{d.decision}</span>
                  <span>{d.amount ? formatMoney(d.amount, d.currency) : 'Invalid request'}</span>
                  <span className="decision__code">{d.reason_code}</span>
                  <span className="muted">{d.version_no ? `v${d.version_no}` : 'no approved version'} · {formatDateTime(d.created_at)}</span>
                </button>
                {openDecision === d.id && <DecisionAuditDetail projectId={projectId} decisionId={d.id} onShowVersion={showVersion} />}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card" aria-labelledby="timeline-title">
        <div className="card__head">
          <h2 id="timeline-title" className="card__title">Audit timeline</h2>
          {timelineMeta && <span className="muted">{timelineMeta.total} recorded event(s)</span>}
        </div>
        {timelineMeta && <ul className="proposal__limits">{timelineMeta.limitations.map((l) => <li key={l}>{l}</li>)}</ul>}
        {timelineError && <ErrorNotice error={timelineError} onRetry={() => loadTimeline(0)} />}
        {!timelineError && events.length === 0 && loadingTimeline && <Loading label="Loading timeline…" />}
        <ol className="timeline">
          {events.map((e) => (
            <li key={e.id} className={`timeline__item timeline__item--${e.source}${e.authoritative ? ' is-authoritative' : ''}`}>
              <span className="timeline__time">{formatDateTime(e.at)}</span>
              <span className="timeline__source">{SOURCE_LABELS[e.source]}</span>
              <span className="timeline__title">{e.title}</span>
              <span className="timeline__meta">
                {e.actor_name ? `${e.actor_name} (${e.actor_role})` : 'System'}
                {e.refs.decision_id && <> · <button type="button" className="link-button" onClick={() => showDecision(e.refs.decision_id)}>decision</button></>}
                {e.refs.version_no && <> · <button type="button" className="link-button" onClick={() => showVersion(e.refs.version_no)}>v{e.refs.version_no}</button></>}
              </span>
              {e.detail && <span className="timeline__detail">{e.detail}</span>}
            </li>
          ))}
        </ol>
        {timelineMeta?.next_offset != null && (
          <button type="button" className="button button--ghost" disabled={loadingTimeline} onClick={() => loadTimeline(timelineMeta.next_offset)}>
            {loadingTimeline ? 'Loading…' : 'Load more events'}
          </button>
        )}
      </section>

      <section className="card" aria-labelledby="export-title">
        <div className="card__head">
          <h2 id="export-title" className="card__title">Export audit records</h2>
        </div>
        <p className="card__text card__text--spaced">
          Generated by the backend from the database. The JSON export includes a SHA-256 checksum of its content in its
          manifest. It is a convenience copy, not a legal certificate or a signature. It never contains access keys,
          session tokens or PayPal credentials.
        </p>
        <div className="form__buttons">
          <button type="button" className="button" onClick={() => exportFile('json')} disabled={Boolean(exportState?.busy)}>Download full audit (JSON)</button>
          {['decisions', 'invoices', 'versions', 'timeline'].map((t) => (
            <button key={t} type="button" className="button button--secondary" onClick={() => exportFile('csv', t)} disabled={Boolean(exportState?.busy)}>CSV: {t}</button>
          ))}
        </div>
        {exportState?.busy && <p className="muted">Preparing export…</p>}
        {exportState?.done && <p className="notice notice--ok">Downloaded {exportState.done}{exportState.sha256 ? `. Content SHA-256: ${exportState.sha256}` : ''}</p>}
        {exportState?.error && <p className="form__error" role="alert">{exportState.error}</p>}
      </section>
    </div>
  )
}
