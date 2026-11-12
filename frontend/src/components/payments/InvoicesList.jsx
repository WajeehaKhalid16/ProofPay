import { openAudit, providerLinkLabel } from '../../lib/audit.js'
import { useState } from 'react'
import { cancelInvoice, getInvoice, payWithBraintree, refreshBraintree, refreshInvoice, submitInvoice } from '../../api/payments.js'
import { formatDateTime, formatMoney } from '../../lib/format.js'
import { BRAINTREE_TEST_CARDS, invoiceActions, stateLabel, STATE_TONE } from '../../lib/payments.js'
import { shortHash } from '../../lib/versionDiff.js'

function InvoiceRow({ projectId, invoice, session, paypalConfigured, localTestServer, braintreeConfigured, onChanged }) {
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)
  const [events, setEvents] = useState(null)
  const [confirmCancel, setConfirmCancel] = useState(false)
  const actions = invoiceActions(invoice.state, session.role, invoice.payment_provider)
  const [confirmPay, setConfirmPay] = useState(false)
  const [testCard, setTestCard] = useState('visa')
  const viaBraintree = invoice.payment_provider === 'braintree'

  async function act(name, fn) {
    setBusy(name)
    setError(null)
    try {
      await fn()
      setConfirmCancel(false)
      setConfirmPay(false)
      setTestCard('visa')
      onChanged?.()
    } catch (err) {
      setError(err)
      onChanged?.()
    } finally {
      setBusy(null)
    }
  }

  return (
    <li className={`invoice invoice--${STATE_TONE[invoice.state]}`}>
      <div className="invoice__head">
        <span className={`inv-state inv-state--${STATE_TONE[invoice.state]}`}>{stateLabel(invoice)}</span>
        <span className="invoice__amount">{formatMoney(invoice.amount, invoice.currency)}</span>
        <span>{invoice.milestone_name}</span>
      </div>
      <dl className="decision__facts">
        <div><dt>Recipient</dt><dd>{invoice.recipient_name} · {invoice.recipient_email}</dd></div>
        <div><dt>Agreement</dt><dd>v{invoice.version_no} · {shortHash(invoice.content_hash)}</dd></div>
        <div><dt>Invoice no.</dt><dd><code>{invoice.invoice_number}</code></dd></div>
        <div><dt>PayPal id</dt><dd>{invoice.paypal_invoice_id ? <code>{invoice.paypal_invoice_id}</code> : 'Not created at PayPal'}{invoice.paypal_status ? ` · PayPal status ${invoice.paypal_status}` : ''}</dd></div>
        {(viaBraintree || invoice.braintree_transaction_id) && (
          <div><dt>Braintree</dt><dd>{invoice.braintree_transaction_id ? <>Sandbox transaction <code>{invoice.braintree_transaction_id}</code> · status {invoice.braintree_status}{invoice.paid_at ? ` · charged ${formatDateTime(invoice.paid_at)}` : ''}</> : 'No successful Braintree transaction'}</dd></div>
        )}
        <div><dt>Timeline</dt><dd>Authorized {formatDateTime(invoice.created_at)}{invoice.paypal_created_at ? ` · created ${formatDateTime(invoice.paypal_created_at)}` : ''}{invoice.sent_at ? ` · sent ${formatDateTime(invoice.sent_at)}` : ''}{invoice.last_synced_at ? ` · synced ${formatDateTime(invoice.last_synced_at)}` : ''}</dd></div>
      </dl>
      {invoice.recipient_view_url && invoice.state !== 'CANCELLED' && (
        <a className="invoice__link" href={invoice.recipient_view_url} target="_blank" rel="noreferrer noopener">{providerLinkLabel(localTestServer)} ↗</a>
      )}
      {invoice.error_message && (
        <p className="notice notice--error">{invoice.state === 'UNKNOWN' ? 'Uncertain: ' : 'Last error: '}{invoice.error_message}</p>
      )}
      {invoice.state === 'UNKNOWN' && viaBraintree && (
        <p className="muted">Braintree may or may not have charged this payment. ProofPay searches Braintree for this invoice number before any retry, so it is never charged twice.</p>
      )}
      {invoice.state === 'UNKNOWN' && !viaBraintree && (
        <p className="muted">PayPal may or may not have created this invoice. ProofPay will search PayPal by invoice number before doing anything else, so it is never created twice.</p>
      )}
      <div className="form__buttons">
        {actions.submit && (
          <button type="button" className="button" disabled={busy !== null || !paypalConfigured} title={!paypalConfigured ? 'PayPal Sandbox is not configured' : undefined}
            onClick={() => act('submit', () => submitInvoice(projectId, invoice.id))}>
            {busy === 'submit' ? 'Working…' : actions.submitLabel}
          </button>
        )}
        {actions.refresh && (
          <button type="button" className="button button--secondary" disabled={busy !== null || !paypalConfigured} onClick={() => act('refresh', () => refreshInvoice(projectId, invoice.id))}>
            {busy === 'refresh' ? 'Refreshing…' : 'Refresh status'}
          </button>
        )}
        {actions.braintreePay && !confirmPay && (
          <button type="button" className="button" disabled={busy !== null || !braintreeConfigured} title={!braintreeConfigured ? 'Braintree Sandbox is not configured' : undefined}
            onClick={() => setConfirmPay(true)}>
            {actions.braintreePayLabel}
          </button>
        )}
        {actions.braintreeRefresh && (
          <button type="button" className="button button--secondary" disabled={busy !== null || !braintreeConfigured} onClick={() => act('bt-refresh', () => refreshBraintree(projectId, invoice.id))}>
            {busy === 'bt-refresh' ? 'Checking…' : 'Refresh Braintree status'}
          </button>
        )}
        {actions.cancel && !confirmCancel && (
          <button type="button" className="button button--ghost" disabled={busy !== null} onClick={() => setConfirmCancel(true)}>Cancel invoice…</button>
        )}
        <button type="button" className="icon-button" onClick={() => openAudit(invoice.decision_id)}>Audit trail</button>
        <button type="button" className="icon-button" onClick={async () => setEvents(events ? null : (await getInvoice(projectId, invoice.id)).events)}>
          {events ? 'Hide history' : 'History'}
        </button>
      </div>
      {confirmPay && (
        <div className="notice notice--warn" role="alertdialog">
          <p className="notice__title">Pay {formatMoney(invoice.amount, invoice.currency)} in the Braintree Sandbox?</p>
          <p className="notice__text">
            This charges a Braintree Sandbox test card for exactly the amount the gateway authorized under agreement v{invoice.version_no}. No real money moves.
          </p>
          <label className="field__label" htmlFor={`card-${invoice.id}`}>Sandbox test card</label>
          <select id={`card-${invoice.id}`} className="input" value={testCard} onChange={(e) => setTestCard(e.target.value)}>
            {BRAINTREE_TEST_CARDS.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
          </select>
          <div className="form__buttons">
            <button type="button" className="button button--ghost" onClick={() => setConfirmPay(false)}>Not now</button>
            <button type="button" className="button" disabled={busy !== null} onClick={() => act('bt-pay', () => payWithBraintree(projectId, invoice.id, testCard))}>
              {busy === 'bt-pay' ? 'Charging…' : 'Confirm payment'}
            </button>
          </div>
        </div>
      )}
      {confirmCancel && (
        <div className="notice notice--warn" role="alertdialog">
          <p className="notice__title">Cancel this invoice?</p>
          <p className="notice__text">
            {invoice.state === 'AUTHORIZED' ? 'It has not reached PayPal; the reservation is released.' : 'PayPal cancels it (the client is notified) and the reservation is released.'}
          </p>
          <div className="form__buttons">
            <button type="button" className="button button--ghost" onClick={() => setConfirmCancel(false)}>Keep</button>
            <button type="button" className="button" disabled={busy !== null} onClick={() => act('cancel', () => cancelInvoice(projectId, invoice.id))}>Cancel invoice</button>
          </div>
        </div>
      )}
      {error && <p className="form__error" role="alert">{error.message}</p>}
      {events && (
        <ol className="memory__history">
          {events.map((e, i) => (
            <li key={i}>{formatDateTime(e.created_at)} · <strong>{e.to_state}</strong> ({e.event}) {e.detail && <span className="muted">{e.detail}</span>}</li>
          ))}
        </ol>
      )}
    </li>
  )
}

export default function InvoicesList({ projectId, invoices, session, paypalConfigured, localTestServer, braintreeConfigured, onChanged }) {
  if (!invoices.length) return <p className="muted">No invoices yet. An invoice appears here after the gateway allows a request.</p>
  return (
    <ul className="invoices">
      {invoices.map((inv) => (
        <InvoiceRow key={inv.id} projectId={projectId} invoice={inv} session={session} paypalConfigured={paypalConfigured} localTestServer={localTestServer} braintreeConfigured={braintreeConfigured} onChanged={onChanged} />
      ))}
    </ul>
  )
}
