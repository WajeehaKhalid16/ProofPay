import { useState } from 'react'
import { workspaceHref } from '../../lib/routes.js'
import { listSessions, removeSession } from '../../lib/session.js'
import { formatDateTime } from '../../lib/format.js'
import { EmptyState } from '../common/States.jsx'
import AccessKeysCard from './AccessKeysCard.jsx'
import ProjectCreateForm from './ProjectCreateForm.jsx'
import SignInForm from './SignInForm.jsx'

export default function ProjectsPanel() {
  const [created, setCreated] = useState(null)
  const [sessions, setSessions] = useState(() => listSessions())

  const forget = (participantId) => {
    removeSession(participantId)
    setSessions(listSessions())
  }

  return (
    <div className="stack">
      {created ? (
        <AccessKeysCard created={created} onDone={() => setCreated(null)} />
      ) : (
        <section className="card" aria-labelledby="new-project-title">
          <div className="card__head">
            <h2 id="new-project-title" className="card__title">New workspace</h2>
          </div>
          <p className="card__text card__text--spaced">
            Creates the project with a freelancer and a client identity, each with its own access key. Names are display
            names for this demo, not verified accounts.
          </p>
          <ProjectCreateForm onCreated={setCreated} />
        </section>
      )}

      <section className="card" aria-labelledby="sessions-title">
        <div className="card__head">
          <h2 id="sessions-title" className="card__title">Your identities on this device</h2>
        </div>
        {sessions.length === 0 ? (
          <EmptyState title="Not signed in to any workspace">Create a workspace or sign in with an access key.</EmptyState>
        ) : (
          <ul className="project-list">
            {sessions.map((s) => (
              <li key={s.participantId} className="session-row">
                <a className="project-item" href={workspaceHref(s.projectId, s.participantId)}>
                  <div className="project-item__main">
                    <p className="project-item__title">{s.projectTitle}</p>
                    <p className="project-item__parties">
                      <span className={`role-badge role-badge--${s.role}`}>{s.role}</span> {s.displayName}
                    </p>
                  </div>
                  <div className="project-item__meta">
                    <span className="muted">Session until {formatDateTime(s.expiresAt)}</span>
                  </div>
                </a>
                <button type="button" className="icon-button" onClick={() => forget(s.participantId)} aria-label={`Forget ${s.displayName} on this device`}>
                  Forget
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card" aria-labelledby="signin-title">
        <div className="card__head">
          <h2 id="signin-title" className="card__title">Sign in with an access key</h2>
        </div>
        <SignInForm />
      </section>
    </div>
  )
}
