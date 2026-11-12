import { useState } from 'react'
import { extractMemories, listMemories, memoryHistory, reviewMemories, searchMemories } from '../../api/memory.js'
import { useAsync } from '../../hooks/useAsync.js'
import { formatDateTime } from '../../lib/format.js'
import { EmptyState, ErrorNotice, Loading } from '../common/States.jsx'

const CATEGORY = {
  preference: 'Preference',
  requirement: 'Requirement',
  decision_mentioned: 'Decision mentioned',
  open_question: 'Open question',
  constraint: 'Constraint',
  financial_discussion: 'Money discussed',
  context: 'Context',
}

export function SourceLinks({ sources }) {
  return (
    <span className="sources">
      {sources.map((s) => (
        <a
          key={s.message_id}
          href={`#msg-${s.message_id}`}
          onClick={(e) => {
            e.preventDefault()
            document.getElementById(`msg-${s.message_id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
          }}
          title={`“${s.excerpt}” — ${s.stated_by_name || s.stated_by_role}`}
        >
          #{s.message_id}
        </a>
      ))}
    </span>
  )
}

function MemoryItem({ projectId, memory, children }) {
  const [history, setHistory] = useState(null)
  const [error, setError] = useState(null)

  async function toggleHistory() {
    if (history) return setHistory(null)
    try {
      setHistory(await memoryHistory(projectId, memory.id))
    } catch (err) {
      setError(err)
    }
  }

  return (
    <li className={`memory memory--${memory.status}`}>
      <div className="memory__head">
        <span className="memory__cat">{CATEGORY[memory.category]}</span>
        <span className={`memory__basis memory__basis--${memory.basis}`}>{memory.basis === 'direct' ? 'Stated' : 'Inferred'}</span>
        {memory.status !== 'active' && <span className="memory__status">{memory.status}</span>}
        <SourceLinks sources={memory.sources} />
      </div>
      <p className="memory__statement">{memory.statement}</p>
      {memory.sources.map((s) => (
        <blockquote key={s.message_id} className="memory__quote">
          “{s.excerpt}” <span className="muted">— {s.stated_by_name || s.stated_by_role} ({s.stated_by_role}), message #{s.message_id}</span>
        </blockquote>
      ))}
      {children}
      {(memory.supersedes_id || memory.superseded_by_id) && (
        <button type="button" className="icon-button" onClick={toggleHistory}>{history ? 'Hide history' : 'Show history'}</button>
      )}
      {error && <p className="field__error">{error.message}</p>}
      {history && (
        <ol className="memory__history">
          {history.chain.map((m) => (
            <li key={m.id} className={m.id === memory.id ? 'is-current' : ''}>
              <span className="memory__status">{m.status}</span> {m.statement} <span className="muted">({formatDateTime(m.created_at)})</span>
            </li>
          ))}
        </ol>
      )}
    </li>
  )
}

export default function MemoryPanel({ projectId }) {
  const [reload, setReload] = useState(0)
  const [showOld, setShowOld] = useState(false)
  const memories = useAsync(
    (signal) => listMemories(projectId, showOld ? ['active', 'superseded'] : ['active'], { signal }),
    [projectId, reload, showOld],
  )
  const [extraction, setExtraction] = useState(null)
  const [decisions, setDecisions] = useState({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)

  async function extract() {
    setBusy(true)
    setError(null)
    try {
      const r = await extractMemories(projectId)
      setExtraction(r)
      setDecisions(Object.fromEntries(r.candidates.filter((c) => c.status === 'candidate').map((c) => [c.id, 'accept'])))
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  async function saveReview() {
    setBusy(true)
    setError(null)
    try {
      const accept = Object.keys(decisions).filter((id) => decisions[id] === 'accept')
      const reject = Object.keys(decisions).filter((id) => decisions[id] === 'reject')
      await reviewMemories(projectId, accept, reject)
      setExtraction(null)
      setDecisions({})
      setReload((n) => n + 1)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  async function search(e) {
    e.preventDefault()
    if (!query.trim()) return setResults(null)
    try {
      setResults(await searchMemories(projectId, query.trim()))
    } catch (err) {
      setError(err)
    }
  }

  return (
    <section className="card" aria-labelledby="memory-title">
      <div className="card__head">
        <h2 id="memory-title" className="card__title">Project memory</h2>
        <span className="badge">Context, not agreement</span>
      </div>
      <p className="notice notice--info memory-note">
        Memories summarise what people said, with the exact words they come from. They are never agreement terms,
        approvals or payment authority. Only a frozen version approved by both parties is authoritative.
      </p>

      <div className="extraction__actions">
        <button type="button" className="button" onClick={extract} disabled={busy}>
          {busy && !extraction ? 'Reading conversation…' : 'Extract memories from conversation'}
        </button>
      </div>
      {error && <ErrorNotice error={error} title="Memory action failed" />}

      {extraction && (
        <div className="proposal">
          <p className="proposal__meta">
            Candidates from {extraction.provider} · {extraction.model} · {extraction.messages_considered} message(s). Not saved as memory until you accept them.
          </p>
          <ul className="proposal__limits">{extraction.limitations.map((t) => <li key={t}>{t}</li>)}</ul>
          {extraction.candidates.length === 0 && <p className="muted">No new candidates passed the checks.</p>}
          <ul className="memories">
            {extraction.candidates.map((c) => (
              <MemoryItem key={c.id} projectId={projectId} memory={c}>
                {c.status === 'candidate' ? (
                  <div className="segmented" role="radiogroup" aria-label="Decision">
                    {['accept', 'reject'].map((d) => (
                      <button key={d} type="button" role="radio" aria-checked={decisions[c.id] === d} className={`segmented__option${decisions[c.id] === d ? ' is-active' : ''}`} onClick={() => setDecisions((x) => ({ ...x, [c.id]: d }))}>
                        {d === 'accept' ? 'Keep' : 'Discard'}
                      </button>
                    ))}
                  </div>
                ) : (
                  <p className="muted">Duplicate of an existing memory; not added.</p>
                )}
              </MemoryItem>
            ))}
          </ul>
          {extraction.rejected.length > 0 && (
            <div className="notice notice--warn">
              <p className="notice__title">Rejected by ProofPay's checks ({extraction.rejected.length})</p>
              <ul className="issue-list">
                {extraction.rejected.map((r, i) => <li key={i}><strong>{r.statement}</strong> — {r.reason}</li>)}
              </ul>
            </div>
          )}
          <div className="form__buttons">
            <button type="button" className="button button--ghost" onClick={() => setExtraction(null)} disabled={busy}>Close (leave undecided)</button>
            {Object.keys(decisions).length > 0 && (
              <button type="button" className="button" onClick={saveReview} disabled={busy}>Save decisions</button>
            )}
          </div>
        </div>
      )}

      <form className="memory-search" onSubmit={search}>
        <label className="visually-hidden" htmlFor="memory-q">Search memories</label>
        <input id="memory-q" className="input" placeholder="Find relevant memories, e.g. budget" value={query} onChange={(e) => setQuery(e.target.value)} />
        <button type="submit" className="button button--secondary">Search</button>
      </form>
      {results && (
        <div className="memory-results">
          <p className="approvals__title">Most relevant ({results.length})</p>
          {results.length === 0 ? <p className="muted">No active memory matches.</p> : (
            <ul className="memories">
              {results.map((r) => <MemoryItem key={r.memory.id} projectId={projectId} memory={r.memory} />)}
            </ul>
          )}
        </div>
      )}

      <div className="memory-list-head">
        <p className="approvals__title">Active memories</p>
        <label className="muted"><input type="checkbox" checked={showOld} onChange={(e) => setShowOld(e.target.checked)} /> Show superseded</label>
      </div>
      {memories.loading && !memories.data && <Loading label="Loading memories…" />}
      {memories.error && <ErrorNotice error={memories.error} onRetry={memories.reload} />}
      {memories.data && memories.data.length === 0 && (
        <EmptyState title="No memories yet">Extract memories from the conversation, then keep the ones that are right.</EmptyState>
      )}
      {memories.data && memories.data.length > 0 && (
        <ul className="memories">
          {memories.data.map((m) => <MemoryItem key={m.id} projectId={projectId} memory={m} />)}
        </ul>
      )}
    </section>
  )
}
