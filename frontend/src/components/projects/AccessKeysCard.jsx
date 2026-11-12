import { useState } from 'react'
import { signIn } from '../../api/projects.js'
import { workspaceHref } from '../../lib/routes.js'
import { fromSignIn, saveSession } from '../../lib/session.js'

const ROLE_LABEL = { freelancer: 'Freelancer', client: 'Client' }

// Shown once, right after a project is created. The keys are never shown again.
export default function AccessKeysCard({ created, onDone }) {
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)
  const [copied, setCopied] = useState(null)
  const names = Object.fromEntries(created.project.participants.map((p) => [p.role, p.display_name]))

  async function open(role, newTab) {
    setBusy(role)
    setError(null)
    // Open the tab synchronously (popup blockers), then point it at the workspace.
    const tab = newTab ? window.open('', '_blank') : null
    try {
      const session = fromSignIn(await signIn(created.access_keys[role]))
      saveSession(session)
      const href = workspaceHref(session.projectId, session.participantId)
      if (tab) tab.location.href = `${window.location.pathname}${href}`
      else window.location.hash = href
    } catch (err) {
      tab?.close()
      setError(err)
    } finally {
      setBusy(null)
    }
  }

  async function copy(role) {
    try {
      await navigator.clipboard.writeText(created.access_keys[role])
      setCopied(role)
    } catch {
      setCopied(null)
    }
  }

  return (
    <section className="card keys-card" aria-labelledby="keys-title">
      <div className="card__head">
        <h2 id="keys-title" className="card__title">Workspace created: {created.project.title}</h2>
      </div>
      <div className="notice notice--warn">
        <p className="notice__title">Save these access keys now</p>
        <p className="notice__text">{created.notice}</p>
      </div>
      <ul className="keys">
        {['freelancer', 'client'].map((role) => (
          <li key={role} className="keys__item">
            <div className="keys__who">
              <span className={`role-badge role-badge--${role}`}>{ROLE_LABEL[role]}</span> {names[role]}
            </div>
            <code className="keys__value">{created.access_keys[role]}</code>
            <div className="form__buttons">
              <button type="button" className="button button--ghost" onClick={() => copy(role)}>
                {copied === role ? 'Copied' : 'Copy key'}
              </button>
              <button type="button" className="button button--secondary" disabled={busy !== null} onClick={() => open(role, role === 'client')}>
                {busy === role ? 'Signing in…' : role === 'client' ? 'Open as client in a new tab' : 'Open as freelancer'}
              </button>
            </div>
          </li>
        ))}
      </ul>
      {error && <p className="form__error" role="alert">{error.message}</p>}
      <p className="muted">
        Demo identities: each key signs in one participant. In real use, only the client should hold the client key.
      </p>
      <button type="button" className="button button--ghost" onClick={onDone}>I have saved the keys</button>
    </section>
  )
}
