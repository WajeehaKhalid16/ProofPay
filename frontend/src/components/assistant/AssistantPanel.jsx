import { useState } from 'react'
import { askAssistant, listTurns, turnEvidence } from '../../api/memory.js'
import { useAsync } from '../../hooks/useAsync.js'
import { formatDateTime, formatMoney } from '../../lib/format.js'
import { EVIDENCE_LABELS, shortHash } from '../../lib/versionDiff.js'
import { EmptyState, ErrorNotice, Loading } from '../common/States.jsx'

function Records({ records }) {
  const av = records.approved_version
  return (
    <div className={`records ${av ? 'records--ok' : 'records--none'}`}>
      <p className="records__title">Agreement records (read from the database)</p>
      {av ? (
        <p>
          Version {av.version_no} is approved by both parties: total <strong>{formatMoney(av.total_amount, av.currency)}</strong>,{' '}
          {av.milestones.length} milestone(s), hash <code>{shortHash(av.content_hash)}</code>.{' '}
          {av.approvals.map((a) => `${a.participant_name} (${a.role}) ${formatDateTime(a.approved_at)}`).join('; ')}
        </p>
      ) : (
        <p><strong>No fully approved agreement exists.</strong> {records.explanation}</p>
      )}
    </div>
  )
}

function Evidence({ refs }) {
  if (!refs.length) return null
  return (
    <ul className="evidence">
      {refs.map((e) => (
        <li key={`${e.type}:${e.id}`} className={`evidence__item evidence__item--${e.type}${e.authoritative ? ' is-authoritative' : ''}`}>
          <span className="evidence__type">{EVIDENCE_LABELS[e.type]}{e.authoritative ? ' · authoritative' : ''}</span>
          {e.type === 'message' ? (
            <a href={`#msg-${e.id}`} onClick={(ev) => { ev.preventDefault(); document.getElementById(`msg-${e.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' }) }}>{e.label}</a>
          ) : (
            <span>{e.label}</span>
          )}
          <span className="evidence__excerpt">{e.excerpt}</span>
        </li>
      ))}
    </ul>
  )
}

function AnswerCard({ projectId, turn }) {
  const [details, setDetails] = useState(null)
  const [error, setError] = useState(null)
  const source = turn.generated_by === 'records' ? 'Answered from agreement records (no AI)' : turn.generated_by === 'model' ? 'AI answer checked against cited evidence' : 'No answer generated'

  async function loadDetails() {
    if (details) return setDetails(null)
    try {
      setDetails(await turnEvidence(projectId, turn.id))
    } catch (err) {
      setError(err)
    }
  }

  return (
    <article className={`answer answer--${turn.status}`}>
      <p className="answer__q"><strong>{turn.asked_by_name}:</strong> {turn.question} <span className="muted">{formatDateTime(turn.created_at)}</span></p>
      <div className="answer__badges">
        <span className={`status-chip status-chip--${turn.status === 'answered' ? 'fully_approved' : 'superseded'}`}>{turn.status === 'answered' ? 'Answered' : 'Abstained'}</span>
        <span className="badge">{source}</span>
        {turn.confidence !== 'not_applicable' && <span className="badge">{turn.confidence === 'supported' ? 'Supported by cited evidence' : 'Partly supported'}</span>}
      </div>
      <p className="answer__text">{turn.answer}</p>
      {turn.abstention_reason && <p className="muted">Reason: {turn.abstention_reason}</p>}
      <Records records={turn.agreement_records} />
      {turn.contradictions.length > 0 && (
        <div className="notice notice--warn">
          <p className="notice__title">Conflicting information</p>
          <ul className="issue-list">
            {turn.contradictions.map((c, i) => <li key={i}>{c.message}</li>)}
          </ul>
        </div>
      )}
      {turn.warnings.length > 0 && (
        <ul className="answer__warnings">{turn.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
      )}
      <Evidence refs={turn.evidence} />
      {turn.rejected_references.length > 0 && (
        <p className="muted">{turn.rejected_references.length} reference(s) from the AI did not match real project evidence and were removed.</p>
      )}
      {turn.evidence.length > 0 && (
        <button type="button" className="icon-button" onClick={loadDetails}>{details ? 'Hide evidence check' : 'Re-check evidence in the database'}</button>
      )}
      {error && <p className="field__error">{error.message}</p>}
      {details && (
        <ul className="evidence-check">
          {details.map((d) => (
            <li key={`${d.type}:${d.id}`}>{EVIDENCE_LABELS[d.type]} {d.id.length > 12 ? d.id.slice(0, 8) + '…' : d.id}: {d.exists ? 'found in this project' : 'NOT FOUND'}</li>
          ))}
        </ul>
      )}
    </article>
  )
}

export default function AssistantPanel({ projectId }) {
  const turns = useAsync((signal) => listTurns(projectId, { signal }), [projectId])
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function ask(e) {
    e.preventDefault()
    if (!question.trim()) return
    setBusy(true)
    setError(null)
    try {
      const answer = await askAssistant(projectId, question.trim())
      turns.setData([...(turns.data ?? []), answer])
      setQuestion('')
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card" aria-labelledby="assistant-title">
      <div className="card__head">
        <h2 id="assistant-title" className="card__title">Ask ProofPay</h2>
        <span className="badge">Evidence-checked, may abstain</span>
      </div>
      <p className="card__text card__text--spaced">
        Questions about agreed terms, totals or approvals are answered from the database records, not by the AI. Other
        questions are answered from the conversation and memory, with references checked by the server. When the
        evidence is not enough, ProofPay says so instead of guessing. It cannot approve, invoice or change anything.
      </p>
      {turns.loading && !turns.data && <Loading label="Loading questions…" />}
      {turns.error && <ErrorNotice error={turns.error} onRetry={turns.reload} />}
      {turns.data && turns.data.length === 0 && (
        <EmptyState title="No questions yet">Try “What is the approved total?” or “What did the client say about the deadline?”</EmptyState>
      )}
      <div className="answers">
        {turns.data?.map((t) => <AnswerCard key={t.id} projectId={projectId} turn={t} />)}
      </div>
      <form className="composer" onSubmit={ask} noValidate>
        <label className="visually-hidden" htmlFor="assistant-q">Question</label>
        <textarea id="assistant-q" className="input" rows={2} maxLength={1000} value={question} placeholder="Ask about this project…" onChange={(e) => setQuestion(e.target.value)} />
        {error && <p className="field__error" role="alert">{error.message}</p>}
        <div className="composer__foot">
          <span className="muted">Answers are saved to this project.</span>
          <button type="submit" className="button" disabled={busy || !question.trim()}>{busy ? 'Checking evidence…' : 'Ask'}</button>
        </div>
      </form>
    </section>
  )
}
