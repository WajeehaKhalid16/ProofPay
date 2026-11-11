import { useEffect, useRef, useState } from 'react'
import { listMessages, postMessage } from '../../api/messages.js'
import { useAsync } from '../../hooks/useAsync.js'
import { fieldErrorMap, formatDateTime } from '../../lib/format.js'
import { EmptyState, ErrorNotice, Loading } from '../common/States.jsx'

export default function ConversationPanel({ project, refreshKey }) {
  const messages = useAsync((signal) => listMessages(project.id, { signal }), [project.id, refreshKey])
  const [role, setRole] = useState('freelancer')
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState(null)
  const listRef = useRef(null)

  const names = { freelancer: project.freelancer_name, client: project.client_name, assistant: 'AI assistant' }

  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight
  }, [messages.data])

  async function send(e) {
    e.preventDefault()
    if (!text.trim()) {
      setError({ message: 'Write a message first.', fields: [] })
      return
    }
    setSending(true)
    setError(null)
    try {
      const saved = await postMessage(project.id, role, text)
      messages.setData([...(messages.data ?? []), saved])
      setText('')
    } catch (err) {
      setError(err)
    } finally {
      setSending(false)
    }
  }

  const fieldErrors = fieldErrorMap(error?.fields)

  return (
    <section className="card conversation" aria-labelledby="conversation-title">
      <div className="card__head">
        <h2 id="conversation-title" className="card__title">Conversation</h2>
        <span className="muted">Saved to the project</span>
      </div>

      <div className="conversation__list" ref={listRef}>
        {messages.loading && !messages.data && <Loading label="Loading conversation…" />}
        {messages.error && <ErrorNotice error={messages.error} onRetry={messages.reload} title="Could not load messages" />}
        {messages.data && messages.data.length === 0 && (
          <EmptyState title="No messages yet">
            Discuss scope, deliverables, price and milestones here. The AI can propose draft terms from this conversation.
          </EmptyState>
        )}
        {messages.data?.map((m) => (
          <article key={m.id} className={`message message--${m.role}`}>
            <header className="message__head">
              <span className="message__author">{names[m.role]}</span>
              <span className="message__role">{m.role === 'assistant' ? 'Not a party' : m.role}</span>
              <time className="message__time" dateTime={m.created_at}>{formatDateTime(m.created_at)}</time>
            </header>
            <p className="message__body">{m.content}</p>
          </article>
        ))}
      </div>

      <form className="composer" onSubmit={send} noValidate>
        <div className="segmented" role="radiogroup" aria-label="Post as">
          {['freelancer', 'client'].map((r) => (
            <button
              key={r}
              type="button"
              role="radio"
              aria-checked={role === r}
              className={`segmented__option${role === r ? ' is-active' : ''}`}
              onClick={() => setRole(r)}
            >
              {names[r]} <span className="muted">({r})</span>
            </button>
          ))}
        </div>
        <label className="visually-hidden" htmlFor="composer-text">Message</label>
        <textarea
          id="composer-text"
          className="input composer__text"
          rows={3}
          maxLength={4000}
          placeholder={`Message as ${names[role]}…`}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) send(e)
          }}
        />
        {error && <p className="field__error" role="alert">{fieldErrors.content || error.message}</p>}
        <div className="composer__foot">
          <span className="muted">Demo mode: you choose who is speaking. Ctrl+Enter sends.</span>
          <button type="submit" className="button" disabled={sending}>
            {sending ? 'Sending…' : 'Send'}
          </button>
        </div>
      </form>
    </section>
  )
}
