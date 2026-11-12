import { useEffect, useState } from 'react'
import { setAuthToken } from '../api/client.js'
import { getProject, signOut } from '../api/projects.js'
import { useAsync } from '../hooks/useAsync.js'
import { getSession, removeSession } from '../lib/session.js'
import { AUDIT_EVENT } from '../lib/audit.js'
import { ErrorNotice, Loading } from '../components/common/States.jsx'
import AuditPanel from '../components/audit/AuditPanel.jsx'
import Icon from '../components/shell/Icons.jsx'
import OverviewPanel from '../components/shell/OverviewPanel.jsx'
import Term, { SectionIntro } from '../components/shell/Term.jsx'
import WorkflowStepper from '../components/shell/WorkflowStepper.jsx'
import { useWorkspaceSummary } from '../hooks/useWorkspaceSummary.js'
import { computeWorkflow } from '../lib/workflow.js'
import AssistantPanel from '../components/assistant/AssistantPanel.jsx'
import MemoryPanel from '../components/memory/MemoryPanel.jsx'
import PaymentsPanel from '../components/payments/PaymentsPanel.jsx'
import ConversationPanel from '../components/workspace/ConversationPanel.jsx'
import DraftPanel from '../components/workspace/DraftPanel.jsx'
import VersionsPanel from '../components/versions/VersionsPanel.jsx'

const SECTIONS = [
  { id: 'overview', label: 'Overview', icon: 'overview' },
  { id: 'conversation', label: 'Conversation', icon: 'conversation' },
  { id: 'agreement', label: 'Agreement', icon: 'agreement' },
  { id: 'memory', label: 'Memory', icon: 'memory' },
  { id: 'payments', label: 'Payments', icon: 'payments' },
  { id: 'audit', label: 'Audit', icon: 'audit' },
  { id: 'assistant', label: 'Ask ProofPay', icon: 'assistant' },
]

const INTROS = {
  conversation: ['Conversation', <>Talk through the work here. Messages are context only: nothing said in the conversation becomes an agreed term until both of you approve a <Term name="frozen version">frozen version</Term>.</>],
  agreement: ['Agreement', <>Write the terms as a draft, freeze them into a numbered version, then approve it separately. Only a version <Term name="approved by both">approved by both</Term> sets payment limits.</>],
  memory: ['Memory', <>Notes the AI extracted from the conversation, each tied to the messages it came from. Memory helps explain what was discussed. It is never an agreed term and never authorizes a payment.</>],
  payments: ['Payments', <>Every invoice request is checked by the <Term name="authorization gateway">Authorization Gateway</Term> against the approved version. Only an ALLOW can be paid, by an explicit human action, in the <Term name="sandbox">Sandbox</Term>.</>],
  audit: ['Audit', <>Evidence for everything that happened: versions and their <Term name="hash chain">hash chain</Term>, approvals, gateway decisions and payment records, with exports.</>],
  assistant: ['Ask ProofPay', <>Ask about this project. Questions about agreed terms are answered from the approved records, not by the AI. Other answers cite their sources, or say when there is not enough evidence.</>],
}

export default function WorkspacePage({ projectId, participantId }) {
  const session = getSession(participantId)
  const validSession = session && session.projectId === projectId
  // This tab acts as exactly one participant: the one named in the URL.
  setAuthToken(validSession ? session.token : null)

  const project = useAsync(
    (signal) => (validSession ? getProject(projectId, { signal }) : Promise.resolve(null)),
    [projectId, participantId],
  )
  const [conversationVersion, setConversationVersion] = useState(0)
  const [draftVersion, setDraftVersion] = useState(0)
  const [versionsVersion, setVersionsVersion] = useState(0)
  const [tab, setTabState] = useState('overview')
  const summary = useWorkspaceSummary(projectId, Boolean(validSession))
  const workflow = summary.data ? computeWorkflow(summary.data, session?.role) : null
  const setTab = (id) => {
    setTabState(id)
    window.scrollTo({ top: 0, behavior: 'auto' })
  }
  const [auditFocus, setAuditFocus] = useState(null)

  useEffect(() => {
    const open = (e) => {
      setAuditFocus(e.detail?.decisionId ?? null)
      setTab('audit')
    }
    window.addEventListener(AUDIT_EVENT, open)
    return () => window.removeEventListener(AUDIT_EVENT, open)
  }, [])

  if (!validSession) {
    return (
      <div className="container layout layout--single">
        <div className="card">
          <ErrorNotice
            title="Not signed in as this participant"
            error={{ message: 'This device has no valid session for that identity. Sign in with your access key on the home page.' }}
          />
          <a className="button button--secondary" href="#/">Go to sign in</a>
        </div>
      </div>
    )
  }

  const sessionLost = project.error && ['SESSION_INVALID', 'SESSION_EXPIRED', 'AUTH_REQUIRED'].includes(project.error.code)

  async function leave() {
    try {
      await signOut()
    } catch {
      // Already invalid on the server; forget it locally anyway.
    }
    removeSession(participantId)
    setAuthToken(null)
    window.location.hash = '#/'
  }

  if (project.loading || project.error || !project.data) {
    return (
      <div className="container layout layout--single">
        <div className="card">
          {project.loading && <Loading label="Opening the workspace…" />}
          {project.error && (
            <>
              <ErrorNotice
                error={project.error}
                onRetry={sessionLost || project.error.code === 'PROJECT_NOT_FOUND' ? undefined : project.reload}
                title={sessionLost ? 'Your session is no longer valid' : 'Could not load the workspace'}
              />
              {sessionLost && <button type="button" className="button button--secondary" onClick={leave}>Sign in again</button>}
            </>
          )}
        </div>
      </div>
    )
  }

  const p = project.data
  const other = p.participants.find((x) => x.id !== session.participantId)
  const current = workflow?.stages.find((s) => s.id === workflow.currentId)
  const badgeFor = (id) => {
    if (!workflow) return null
    if (workflow.next.tab === id && workflow.next.yourTurn) return <span className="nav__badge" title="The next step is yours">Your move</span>
    if (id === 'audit' && workflow.stages[6].state === 'alert') return <span className="nav__badge nav__badge--alert">Check</span>
    return null
  }

  return (
    <div className="workspace">
      <aside className="sidebar" aria-label="Workspace">
        <a className="sidebar__back" href="#/">← All workspaces</a>
        <div className="sidebar__project">
          <p className="sidebar__eyebrow">Workspace</p>
          <p className="sidebar__title">{p.title}</p>
        </div>
        <div className={`identity identity--${session.role}`}>
          <span className={`avatar avatar--${session.role}`} aria-hidden="true">{session.displayName.slice(0, 1).toUpperCase()}</span>
          <div className="identity__text">
            <span className="identity__name">{session.displayName}</span>
            <span className="identity__role">Signed in as the {session.role}</span>
          </div>
        </div>
        <nav className="nav" aria-label="Workspace sections">
          {SECTIONS.map((s) => (
            <button key={s.id} type="button" className={`nav__item${tab === s.id ? ' is-active' : ''}`} aria-current={tab === s.id ? 'page' : undefined} onClick={() => setTab(s.id)}>
              <Icon name={s.icon} />
              <span className="nav__label">{s.label}</span>
              {badgeFor(s.id)}
            </button>
          ))}
        </nav>
        <div className="sidebar__foot">
          <p className="sidebar__note">Demo identity from an access key, not a verified account. Sandbox only: no real money.</p>
          <button type="button" className="button button--ghost sidebar__signout" onClick={leave}><Icon name="signout" /> Sign out</button>
        </div>
      </aside>

      <div className="workspace__main">
        <header className="topbar">
          <div className="topbar__text">
            <h1 className="topbar__title">{p.title}</h1>
            {p.description && <p className="topbar__desc">{p.description}</p>}
          </div>
          <dl className="topbar__facts">
            <div><dt>You</dt><dd>{session.displayName} <span className={`role-badge role-badge--${session.role}`}>{session.role}</span></dd></div>
            {other && <div><dt>With</dt><dd>{other.display_name} <span className={`role-badge role-badge--${other.role}`}>{other.role}</span></dd></div>}
            <div><dt>Agreement</dt><dd>{workflow ? (workflow.authoritativeVersion ? `v${workflow.authoritativeVersion} in force` : workflow.latestVersion ? `v${workflow.latestVersion} not yet approved` : 'No version yet') : '…'}</dd></div>
          </dl>
        </header>

        <WorkflowStepper workflow={workflow} role={session.role} onGo={setTab} loading={summary.loading} hideHint={tab === 'overview'} />
        {summary.error && summary.data && <p className="notice notice--warn">The progress bar could not refresh: {summary.error.message}</p>}

        <div className="section" key={tab}>
          {INTROS[tab] && (
            <SectionIntro title={INTROS[tab][0]} aside={current && current.tab === tab ? <span className="section-intro__step">Current step: {current.label}</span> : null}>
              {INTROS[tab][1]}
            </SectionIntro>
          )}
          {tab === 'overview' && <OverviewPanel project={p} session={session} summary={summary} workflow={workflow ?? computeWorkflow({}, session.role)} onGo={setTab} />}
          {tab === 'conversation' && <ConversationPanel project={p} session={session} refreshKey={conversationVersion} />}
          {tab === 'agreement' && (
            <div className="stack">
              <VersionsPanel
                projectId={p.id}
                session={session}
                refreshKey={versionsVersion}
                onDraftReplaced={() => setDraftVersion((n) => n + 1)}
                onChanged={() => setVersionsVersion((n) => n + 1)}
              />
              <DraftPanel
                projectId={p.id}
                reloadKey={draftVersion}
                onConversationChanged={() => setConversationVersion((n) => n + 1)}
                onFrozen={() => setVersionsVersion((n) => n + 1)}
              />
            </div>
          )}
          {tab === 'memory' && <MemoryPanel projectId={p.id} />}
          {tab === 'payments' && <PaymentsPanel project={p} session={session} onProjectChanged={project.reload} />}
          {tab === 'audit' && <AuditPanel projectId={p.id} focusDecisionId={auditFocus} />}
          {tab === 'assistant' && <AssistantPanel projectId={p.id} />}
        </div>
      </div>
    </div>
  )
}
