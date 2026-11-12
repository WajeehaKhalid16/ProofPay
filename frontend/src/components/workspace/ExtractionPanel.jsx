import { useEffect, useState } from 'react'
import { getAIStatus, proposeTerms } from '../../api/extraction.js'
import { useAsync } from '../../hooks/useAsync.js'
import { formatMoney } from '../../lib/format.js'

// What the local model is doing, by elapsed time. These are honest descriptions of the stages of one
// request, not measured progress: the backend answers only when the whole proposal is ready.
function progressText(seconds) {
  if (seconds < 4) return 'Sending the conversation to the local AI model…'
  if (seconds < 15) return 'The model is reading the conversation…'
  if (seconds < 45) return 'The model is writing the proposed terms…'
  return 'Still working. A small model on a CPU can take a minute, longer right after it starts…'
}

export default function ExtractionPanel({ projectId, onApply, onExtracted }) {
  const status = useAsync((signal) => getAIStatus({ signal }), [])
  const [running, setRunning] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [elapsed, setElapsed] = useState(0)

  useEffect(() => {
    if (!running) return undefined
    const started = Date.now()
    setElapsed(0)
    const timer = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 500)
    return () => clearInterval(timer)
  }, [running])

  async function run() {
    if (running) return
    setRunning(true)
    setError(null)
    setResult(null)
    try {
      const r = await proposeTerms(projectId)
      setResult(r)
      onExtracted?.()
    } catch (err) {
      setError(err)
    } finally {
      setRunning(false)
    }
  }

  const configured = status.data?.configured

  return (
    <section className="card extraction" aria-labelledby="extraction-title">
      <div className="card__head">
        <h2 id="extraction-title" className="card__title">AI term proposal</h2>
        <span className="badge">Needs human review</span>
      </div>
      <p className="card__text card__text--spaced">
        The AI reads the conversation and proposes terms. It cannot save, approve or authorize anything. Simple checks
        remove amounts that are not written as money in the conversation, but they cannot confirm the terms are right.
        A person must review every value.
      </p>

      {status.data && !configured && (
        <div className="notice notice--info">
          <p className="notice__title">AI is not configured</p>
          <p className="notice__text">{status.data.message} You can still write the draft by hand.</p>
        </div>
      )}

      <div className="extraction__actions">
        <button type="button" className="button" onClick={run} disabled={running || status.loading}>
          {running ? 'Working…' : 'Propose terms from conversation'}
        </button>
      </div>

      {running && (
        <div className="ai-progress" role="status" aria-live="polite">
          <div className="ai-progress__bar" aria-hidden="true"><span /></div>
          <p className="ai-progress__text">{progressText(elapsed)}</p>
          <p className="ai-progress__meta">{elapsed}s elapsed · runs on this computer, usually 15 to 30 seconds · nothing is saved until you review it</p>
        </div>
      )}

      {error && (
        <div className="notice notice--error" role="alert">
          <p className="notice__title">No proposal was made</p>
          <p className="notice__text">{error.message}</p>
          {(error.code === 'AI_NOT_CONFIGURED' || error.code === 'AI_UNAVAILABLE') && (
            <p className="notice__text">Use the draft editor to write the terms manually.</p>
          )}
        </div>
      )}

      {result && <ProposalReview result={result} onApply={() => onApply(result.proposal, result.proposal_id)} />}
    </section>
  )
}

function Sources({ ids }) {
  if (!ids?.length) return null
  return (
    <span className="proposal__source" title="Where this amount is written as money. Which milestone it belongs to is not verified.">
      seen in message {ids.map((id) => `#${id}`).join(', ')}
    </span>
  )
}

function ProposalReview({ result, onApply }) {
  const p = result.proposal
  const checks = result.issues.filter((i) => i.source !== 'model')
  const modelQuestions = result.issues.filter((i) => i.source === 'model')
  const rows = [
    ['Title', p.title],
    ['Scope', p.scope],
    ['Currency', p.currency],
    ['Total', p.total_amount && formatMoney(p.total_amount, p.currency), p.total_sources],
    ['Revisions', p.revision_allowance],
    ['Additional terms', p.additional_terms],
  ]

  return (
    <div className="proposal">
      <p className="proposal__meta">
        AI proposal from {result.provider} · {result.model} · {result.messages_considered} message(s) read. Not saved to
        the draft.
      </p>
      <ul className="proposal__limits">
        {result.limitations.map((text) => (
          <li key={text}>{text}</li>
        ))}
      </ul>
      <dl className="proposal__grid">
        {rows.map(([label, value, sources]) => (
          <div key={label} className="proposal__row">
            <dt>{label}</dt>
            <dd className={value == null || value === '' ? 'is-missing' : ''}>
              {value == null || value === '' ? 'Not proposed or removed' : value} <Sources ids={sources} />
            </dd>
          </div>
        ))}
        <div className="proposal__row">
          <dt>Deliverables</dt>
          <dd className={p.deliverables.length ? '' : 'is-missing'}>{p.deliverables.length ? p.deliverables.join('; ') : 'Not proposed'}</dd>
        </div>
      </dl>
      {p.milestones.length > 0 && (
        <ol className="proposal__milestones">
          {p.milestones.map((m, i) => (
            <li key={i}>
              <span>{m.name || 'Unnamed milestone'}</span>
              <span className={m.amount ? '' : 'is-missing'}>{m.amount ? formatMoney(m.amount, m.currency) : 'No amount'}</span>{' '}
              <Sources ids={m.amount_sources} />
            </li>
          ))}
        </ol>
      )}
      {checks.length > 0 && (
        <div className="notice notice--warn">
          <p className="notice__title">Found by ProofPay's checks ({checks.length})</p>
          <ul className="issue-list">
            {checks.map((issue, i) => (
              <li key={i}>
                <span className="issue-list__code">{issue.code}</span> {issue.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {modelQuestions.length > 0 && (
        <div className="notice notice--info">
          <p className="notice__title">Questions written by the AI model ({modelQuestions.length})</p>
          <p className="notice__text">
            This text comes from the model, not from ProofPay's checks. It can be wrong and cannot approve anything.
          </p>
          <ul className="issue-list">
            {modelQuestions.map((issue, i) => (
              <li key={i}>{issue.message}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="extraction__actions">
        <button type="button" className="button button--secondary" onClick={onApply}>
          Load into draft editor
        </button>
        <span className="muted">Nothing is saved until you click Save draft. You can edit everything first.</span>
      </div>
    </div>
  )
}
