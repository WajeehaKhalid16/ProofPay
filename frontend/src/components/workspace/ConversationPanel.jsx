import { useEffect, useRef, useState } from 'react'
import { listMessages, postMessage } from '../../api/messages.js'
import { useAsync } from '../../hooks/useAsync.js'
import { fieldErrorMap, formatDateTime } from '../../lib/format.js'
import { EmptyState, ErrorNotice, Loading } from '../common/States.jsx'

const PAGE = 100

export default function ConversationPanel({ project, session, refreshKey }) {
  const page = useAsync((signal) => listMessages(project.id, { limit: PAGE, signal }), [project.id, refreshKey])
  const [older, setOlder] = useState([])
  const [hasMore, setHasMore] = useState(false)
  const [loadingOlder, setLoadingOlder] = useState(false)
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState(null)
  const listRef = useRef(null)

  useEffect(() => {
    setOlder([])
    setHasMore(Boolean(page.data?.has_more))
  }, [page.data])

  useEffect(() => {
    if (listRef.current && !loadingOlder) listRef.current.scrollTop = listRef.current.scrollHeight
  }, [page.data, loadingOlder])

  const messages = [...older, ...(page.data?.messages ?? [])]

  async function loadOlder() {
    setLoadingOlder(true)
    try {
      const r = await listMessages(project.id, { limit: PAGE, before: messages[0]?.id })
      setOlder((o) => [...r.messages, ...o])
      setHasMore(r.has_more)
    } catch (err) {
      setError(err)
    } finally {
      setLoadingOlder(false)
    }
  }

  async function send(e) {
    e.preventDefault()
    if (!text.trim()) {
      setError({ message: 'Write a message first.', fields: [] })
      return
    }
    setSending(true)
    setError(null)
    try {
      const saved = await postMessage(project.id, text)
      page.setData({ ...(page.data ?? { messages: [] }), messages: [...(page.data?.messages ?? []), saved] })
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
        {hasMore && (
          <button type="button" className="button button--ghost conversation__older" onClick={loadOlder} disabled={loadingOlder}>
            {loadingOlder ? 'Loading…' : 'Load earlier messages'}
          </button>
        )}
        {page.loading && !page.data && <Loading label="Loading conversation…" />}
        {page.error && <ErrorNotice error={page.error} onRetry={page.reload} title="Could not load messages" />}
        {page.data && messages.length === 0 && (
          <EmptyState title="No messages yet">
            Discuss scope, deliverables, price and milestones here. Conversation is context: it never approves anything.
          </EmptyState>
        )}
        {messages.map((m) => (
          <article key={m.id} id={`msg-${m.id}`} className={`message message--${m.role}${m.participant_id === session.participantId ? ' message--mine' : ''}`}>
            <header className="message__head">
              <span className="message__author">{m.role === 'assistant' ? 'AI assistant' : m.author_name || m.role}</span>
              <span className="message__role">{m.role === 'assistant' ? 'Not a party' : m.role}</span>
              <span className="message__num">#{m.id}</span>
              <time className="message__time" dateTime={m.created_at}>{formatDateTime(m.created_at)}</time>
            </header>
            <p className="message__body">{m.content}</p>
          </article>
        ))}
      </div>

      <form className="composer" onSubmit={send} noValidate>
        <label className="visually-hidden" htmlFor="composer-text">Message</label>
        <textarea
          id="composer-text"
          className="input composer__text"
          rows={3}
          maxLength={4000}
          placeholder={`Message as ${session.displayName} (${session.role})…`}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) send(e)
          }}
        />
        {error && <p className="field__error" role="alert">{fieldErrors.content || error.message}</p>}
        <div className="composer__foot">
          <span className="muted">Posting as {session.displayName} ({session.role}). Ctrl+Enter sends.</span>
          <button type="submit" className="button" disabled={sending}>
            {sending ? 'Sending…' : 'Send'}
          </button>
        </div>
      </form>
    </section>
  )
}
