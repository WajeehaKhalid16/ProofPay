import { isLocalTestServer } from '../../lib/audit.js'
import { useState } from 'react'
import { getBalances, listDecisions, listInvoices, braintreeStatus, paypalStatus, setBillingEmail } from '../../api/payments.js'
import { useAsync } from '../../hooks/useAsync.js'
import { formatMoney } from '../../lib/format.js'
import { shortHash } from '../../lib/versionDiff.js'
import { ErrorNotice, Loading } from '../common/States.jsx'
import DecisionCard from './DecisionCard.jsx'
import InvoicesList from './InvoicesList.jsx'
import RequestInvoice from './RequestInvoice.jsx'

function BillingEmail({ project, session, onSaved }) {
  const me = project.participants.find((p) => p.id === session.participantId)
  const client = project.participants.find((p) => p.role === 'client')
  const [value, setValue] = useState(me?.billing_email ?? '')
  const [state, setState] = useState(null)

  if (session.role !== 'client') {
    return (
      <p className="muted">
        Client invoice email: {client?.billing_email ? <strong>{client.billing_email}</strong> : 'not set yet'}. Only the client can set it, and it is used
        for invoices only after it is frozen into a version both parties approve.
      </p>
    )
  }
  return (
    <form className="memory-search" onSubmit={async (e) => {
      e.preventDefault()
      try {
        await setBillingEmail(value.trim())
        setState({ ok: true, text: 'Saved. Freeze and approve a new version to use it for invoices.' })
        onSaved?.()
      } catch (err) {
        setState({ ok: false, text: err.message })
      }
    }}>
      <label className="field__label" htmlFor="bill-email">Your invoice email (PayPal Sandbox personal account)</label>
      <input id="bill-email" className="input" type="email" value={value} onChange={(e) => setValue(e.target.value)} placeholder="client-sandbox@example.com" />
      <button type="submit" className="button button--secondary">Save</button>
      {state && <p className={state.ok ? 'muted' : 'field__error'}>{state.text}</p>}
    </form>
  )
}

export default function PaymentsPanel({ project, session, onProjectChanged }) {
  const [reload, setReload] = useState(0)
  const data = useAsync(
    (signal) =>
      Promise.all([getBalances(project.id, { signal }), listInvoices(project.id, { signal }), listDecisions(project.id, { signal }), paypalStatus({ signal }), braintreeStatus({ signal })])
        .then(([balances, invoices, decisions, paypal, braintree]) => ({ balances, invoices, decisions, paypal, braintree })),
    [project.id, reload],
  )
  const refresh = () => setReload((n) => n + 1)

  if (data.loading && !data.data) return <section className="card"><Loading label="Loading payments…" /></section>
  if (data.error) return <section className="card"><ErrorNotice error={data.error} onRetry={data.reload} title="Could not load payments" /></section>
  const { balances, invoices, decisions, paypal, braintree } = data.data

  return (
    <div className="stack">
      <section className="card" aria-labelledby="pay-title">
        <div className="card__head">
          <h2 id="pay-title" className="card__title">Payments</h2>
          <span className="badge badge--sandbox">{isLocalTestServer(paypal) ? 'LOCAL TEST SERVER · not PayPal' : 'PayPal Sandbox · test only'}</span>
        </div>
        <p className={`notice ${paypal.configured && !isLocalTestServer(paypal) ? 'notice--info' : 'notice--warn'}`}>
          {paypal.configured ? paypal.message : `PayPal Sandbox is not configured: ${paypal.message} Gateway decisions still work; invoices cannot be created until it is configured.`}
        </p>
        <p className={`notice ${braintree.configured ? 'notice--info' : 'notice--warn'}`}>
          <strong>Braintree Sandbox:</strong> {braintree.configured ? braintree.message : `not configured. ${braintree.message}`}{' '}
          The client pays an authorized invoice with an explicit confirmation; blocked requests never reach Braintree.
        </p>
        <p className="card__text card__text--spaced">
          Invoices are checked by a deterministic gateway against the latest version approved by both parties. An authorized
          request only reserves the amount. An invoice is a payment request: no money moves until the client pays it in PayPal.
        </p>
        <BillingEmail project={project} session={session} onSaved={() => { refresh(); onProjectChanged?.() }} />

        {balances.has_approved_version ? (
          <>
            <div className="balances">
              <div><span className="totals__label">Approved total (v{balances.version_no})</span><span className="totals__value">{formatMoney(balances.approved_total, balances.currency)}</span></div>
              <div><span className="totals__label">Reserved or invoiced</span><span className="totals__value">{formatMoney(balances.reserved_or_billed, balances.currency)}</span></div>
              <div><span className="totals__label">Remaining</span><span className="totals__value">{formatMoney(balances.remaining, balances.currency)}</span></div>
            </div>
            <p className="muted">Agreement hash <code>{shortHash(balances.content_hash)}</code> · Recipient {balances.client_name} · {balances.recipient_email ?? 'no approved invoice email'}</p>
            <div className="table-scroll">
              <table className="snapshot-milestones">
                <thead><tr><th>Milestone</th><th className="num">Approved</th><th className="num">Reserved/invoiced</th><th className="num">Remaining</th></tr></thead>
                <tbody>
                  {balances.milestones.map((m) => (
                    <tr key={m.milestone_id}><td>{m.name}</td><td className="num">{m.approved_amount}</td><td className="num">{m.reserved_or_billed}</td><td className="num">{m.remaining}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <p className="notice notice--warn">{balances.explanation}</p>
        )}
      </section>

      {balances.has_approved_version && <RequestInvoice key={balances.version_no} projectId={project.id} balances={balances} session={session} onDecided={refresh} />}

      <section className="card" aria-labelledby="inv-title">
        <div className="card__head"><h2 id="inv-title" className="card__title">Invoices</h2></div>
        <InvoicesList projectId={project.id} invoices={invoices} session={session} paypalConfigured={paypal.configured} localTestServer={isLocalTestServer(paypal)} braintreeConfigured={braintree.configured} onChanged={refresh} />
      </section>

      <section className="card" aria-labelledby="dec-title">
        <div className="card__head"><h2 id="dec-title" className="card__title">Gateway decision log</h2><span className="badge">Append-only</span></div>
        {decisions.length === 0 ? <p className="muted">No requests yet.</p> : (
          <div className="answers">{decisions.map((d) => <DecisionCard key={d.id} decision={d} compact />)}</div>
        )}
      </section>
    </div>
  )
}
