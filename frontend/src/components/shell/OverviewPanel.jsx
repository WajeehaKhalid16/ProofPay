import { SOURCE_LABELS } from '../../lib/audit.js'
import { formatDateTime, formatMoney } from '../../lib/format.js'
import { stateLabel } from '../../lib/payments.js'
import { STATUS_LABELS, shortHash } from '../../lib/versionDiff.js'
import { actorLabel, billedShare } from '../../lib/workflow.js'
import { EmptyState, ErrorNotice, Loading } from '../common/States.jsx'
import Icon from './Icons.jsx'
import Term from './Term.jsx'

const AGREEMENT_STATE = {
  draft_only: 'Draft only · nothing agreed',
  awaiting_approvals: 'Frozen · waiting for approvals',
  partially_approved: 'Frozen · one approval so far',
  fully_approved: 'Approved by both parties',
}

// Project overview: every figure comes from the summary the backend returned.
export default function OverviewPanel({ project, session, summary, workflow, onGo }) {
  if (summary.loading && !summary.data) return <section className="card"><Loading label="Reading the project’s current state…" /></section>
  if (summary.error && !summary.data) return <section className="card"><ErrorNotice error={summary.error} onRetry={summary.reload} title="Could not load the overview" /></section>
  const { status, versions, balances, invoices, decisions, chain, recent, paypal, braintree } = summary.data
  const latest = versions.length ? versions[versions.length - 1] : null
  const authoritative = versions.find((v) => v.version_no === workflow.authoritativeVersion) ?? null
  const share = billedShare(balances)
  const next = workflow.next
  const other = project.participants.find((p) => p.id !== session.participantId)
  const allows = decisions.filter((d) => d.decision === 'ALLOW').length
  const blocks = decisions.length - allows
  const fresh = !latest && decisions.length === 0

  return (
    <div className="overview">
      <section className={`next-action${next.yourTurn ? ' next-action--mine' : ''}`} aria-labelledby="next-title">
        <div>
          <p className="next-action__eyebrow">{next.yourTurn ? 'Your move' : `Waiting on: ${actorLabel(next.actor).toLowerCase()}`} · step {workflow.stages.findIndex((s) => s.id === next.stage) + 1} of 7</p>
          <h2 id="next-title" className="next-action__title">{next.label}</h2>
          <p className="next-action__text">{next.text}</p>
        </div>
        <button type="button" className="button" onClick={() => onGo(next.tab)}>{next.action} <Icon name="arrow" size={13} /></button>
      </section>

      {fresh && (
        <section className="card onboarding" aria-labelledby="onb-title">
          <h2 id="onb-title" className="card__title">How this workspace works</h2>
          <ol className="onboarding__steps">
            <li><strong>Agree.</strong> Talk, write the terms, then freeze them into a <Term name="frozen version">frozen version</Term>. Both of you approve it separately.</li>
            <li><strong>Request.</strong> The freelancer, or an AI agent, asks to invoice a milestone. The <Term name="authorization gateway">Authorization Gateway</Term> allows it only within what you both approved.</li>
            <li><strong>Pay and verify.</strong> An allowed request is paid in the <Term name="sandbox">Sandbox</Term> by an explicit human action. Every step lands in the audit trail.</li>
          </ol>
        </section>
      )}

      <div className="overview__grid">
        <section className="card stat" aria-labelledby="ov-agreement">
          <p id="ov-agreement" className="stat__label">Agreement</p>
          <p className="stat__value">{AGREEMENT_STATE[status.state] ?? status.state}</p>
          {authoritative ? (
            <p className="stat__meta">
              <span className="ver-badge ver-badge--authoritative">v{authoritative.version_no} sets the limits</span>{' '}
              <Term name="hash">hash</Term> <code>{shortHash(authoritative.content_hash)}</code>
            </p>
          ) : (
            <p className="stat__meta">No version is <Term name="approved by both">approved by both</Term> yet, so nothing can be invoiced.</p>
          )}
          {latest && latest.version_no !== workflow.authoritativeVersion && (
            <p className="stat__meta"><span className="ver-badge ver-badge--latest">v{latest.version_no} {STATUS_LABELS[latest.status].toLowerCase()}</span> not in force yet</p>
          )}
          <button type="button" className="link-button" onClick={() => onGo('agreement')}>Open agreement</button>
        </section>

        <section className="card stat" aria-labelledby="ov-pay">
          <p id="ov-pay" className="stat__label">Payment progress</p>
          {balances.has_approved_version ? (
            <>
              <p className="stat__value">{formatMoney(balances.reserved_or_billed, balances.currency)} <span className="stat__of">of {formatMoney(balances.approved_total, balances.currency)}</span></p>
              <div className="meter" role="img" aria-label={`${Math.round(share * 100)} percent of the approved total is reserved or billed`}>
                <span className="meter__fill" style={{ width: `${share * 100}%` }} />
              </div>
              <p className="stat__meta">{formatMoney(balances.remaining, balances.currency)} remaining · {allows} allowed · {blocks} blocked</p>
            </>
          ) : (
            <>
              <p className="stat__value stat__value--muted">No approved limits yet</p>
              <p className="stat__meta">Payment limits come only from a version both parties approved.</p>
            </>
          )}
          <button type="button" className="link-button" onClick={() => onGo('payments')}>Open payments</button>
        </section>

        <section className="card stat" aria-labelledby="ov-chain">
          <p id="ov-chain" className="stat__label"><Term name="hash chain">Hash chain</Term></p>
          <p className={`stat__value stat__value--${chain.status}`}>
            {chain.status === 'verified' ? 'Verified' : chain.status === 'invalid' ? 'INVALID' : 'Nothing to verify yet'}
          </p>
          <p className="stat__meta">{chain.status === 'empty' ? 'Appears after the first frozen version.' : `${chain.versions_checked} version(s) recomputed by the backend just now.`}</p>
          <button type="button" className="link-button" onClick={() => onGo('audit')}>Open audit trail</button>
        </section>
      </div>

      <div className="overview__grid overview__grid--two">
        <section className="card" aria-labelledby="ov-people">
          <div className="card__head"><h2 id="ov-people" className="card__title">People</h2></div>
          <ul className="people">
            {project.participants.map((p) => (
              <li key={p.id} className={`people__item${p.id === session.participantId ? ' is-you' : ''}`}>
                <span className={`avatar avatar--${p.role}`} aria-hidden="true">{p.display_name.slice(0, 1).toUpperCase()}</span>
                <span className="people__name">{p.display_name}{p.id === session.participantId && <span className="people__you"> (you)</span>}</span>
                <span className={`role-badge role-badge--${p.role}`}>{p.role}</span>
                {latest && <span className="people__status">{latest.approved_roles.includes(p.role) ? `Approved v${latest.version_no}` : `Has not approved v${latest.version_no}`}</span>}
              </li>
            ))}
          </ul>
          <p className="muted">Each browser tab acts as exactly one person. {other ? `${other.display_name} signs in with their own access key.` : ''}</p>
          <ul className="providers">
            <li className={paypal.configured ? 'is-on' : ''}>PayPal Sandbox invoicing: {paypal.configured ? (paypal.target === 'local_test_server' ? 'local test server (not PayPal)' : 'configured') : 'not configured'}</li>
            <li className={braintree.configured ? 'is-on' : ''}>Braintree Sandbox payments: {braintree.configured ? 'configured' : 'not configured'}</li>
          </ul>
        </section>

        <section className="card" aria-labelledby="ov-recent">
          <div className="card__head">
            <h2 id="ov-recent" className="card__title">Recent activity</h2>
            <button type="button" className="link-button" onClick={() => onGo('audit')}>Full timeline</button>
          </div>
          {recent.length === 0 ? (
            <EmptyState title="Nothing recorded yet">Events appear here as versions are frozen, approved and paid.</EmptyState>
          ) : (
            <ol className="activity">
              {recent.map((e) => (
                <li key={e.id} className={`activity__item activity__item--${e.source}`}>
                  <span className="activity__dot" aria-hidden="true" />
                  <span className="activity__title">{e.title}</span>
                  <span className="activity__meta">{SOURCE_LABELS[e.source] ?? e.source} · {e.actor_name ?? 'System'} · {formatDateTime(e.at)}</span>
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>

      {invoices.length > 0 && (
        <section className="card" aria-labelledby="ov-inv">
          <div className="card__head">
            <h2 id="ov-inv" className="card__title">Authorized invoices</h2>
            <button type="button" className="link-button" onClick={() => onGo('payments')}>Manage</button>
          </div>
          <ul className="mini-invoices">
            {invoices.slice(0, 4).map((i) => (
              <li key={i.id}>
                <span className="mini-invoices__amount">{formatMoney(i.amount, i.currency)}</span>
                <span>{i.milestone_name}</span>
                <span className="muted">v{i.version_no}</span>
                <span className="mini-invoices__state">{stateLabel(i)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
