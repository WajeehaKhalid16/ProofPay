import { useMemo, useState } from 'react'
import { askPaymentAgent, requestInvoice } from '../../api/payments.js'
import { formatMoney } from '../../lib/format.js'
import { buildRequest, newIdempotencyKey } from '../../lib/payments.js'
import DecisionCard from './DecisionCard.jsx'

// Manual invoice request with a preview, plus the restricted Payment Agent.
// Both only submit a request; the server-side gateway decides.
export default function RequestInvoice({ projectId, balances, session, onDecided }) {
  // Default to the first milestone with a balance left, otherwise the first one,
  // so the selected value always matches what the dropdown shows.
  const initial = balances.milestones.find((m) => m.status !== 'fully_billed') ?? balances.milestones[0]
  const [milestoneId, setMilestoneId] = useState(initial?.milestone_id ?? '')
  const milestone = balances.milestones.find((m) => m.milestone_id === milestoneId)
  const [amount, setAmount] = useState(initial?.remaining && initial.remaining !== '0.00' ? initial.remaining : '')
  const [description, setDescription] = useState('')
  const [key, setKey] = useState(() => newIdempotencyKey())
  const [previewing, setPreviewing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [decision, setDecision] = useState(null)
  const [agentText, setAgentText] = useState('')
  const [agentResult, setAgentResult] = useState(null)

  const request = useMemo(
    () => buildRequest({ milestoneId, amount, currency: balances.currency, payeeId: balances.client_participant_id, description, idempotencyKey: key }),
    [milestoneId, amount, balances, description, key],
  )
  const isInvoicer = session.role === 'freelancer'

  async function submit() {
    setBusy(true)
    setError(null)
    try {
      const d = await requestInvoice(projectId, request)
      setDecision(d)
      setPreviewing(false)
      setKey(newIdempotencyKey()) // a new request needs a new key; resubmitting the same key is a duplicate
      onDecided?.()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  async function askAgent(e) {
    e.preventDefault()
    if (!agentText.trim()) return
    setBusy(true)
    setError(null)
    setAgentResult(null)
    try {
      setAgentResult(await askPaymentAgent(projectId, agentText.trim()))
      setAgentText('')
      onDecided?.()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card" aria-labelledby="request-title">
      <div className="card__head">
        <h2 id="request-title" className="card__title">Request an invoice</h2>
        <span className="badge">Checked by the gateway</span>
      </div>
      {!isInvoicer && (
        <p className="notice notice--info">Only the freelancer can request invoices. You can follow every decision and invoice below.</p>
      )}
      {isInvoicer && (
        <>
          <div className="form__row">
            <div className="field">
              <label className="field__label" htmlFor="req-ms">Milestone (from the approved version)</label>
              <select id="req-ms" className="input" value={milestoneId} onChange={(e) => { setMilestoneId(e.target.value); const m = balances.milestones.find((x) => x.milestone_id === e.target.value); setAmount(m?.remaining ?? ''); setPreviewing(false) }}>
                {balances.milestones.map((m) => (
                  <option key={m.milestone_id} value={m.milestone_id}>{m.name} · remaining {formatMoney(m.remaining, balances.currency)}</option>
                ))}
              </select>
            </div>
            <div className="field">
              <label className="field__label" htmlFor="req-amount">Amount ({balances.currency})</label>
              <input id="req-amount" className="input input--money" inputMode="decimal" value={amount} onChange={(e) => { setAmount(e.target.value); setPreviewing(false) }} />
            </div>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="req-desc">Invoice description (optional)</label>
            <input id="req-desc" className="input" maxLength={500} value={description} onChange={(e) => { setDescription(e.target.value); setPreviewing(false) }} />
          </div>
          {!previewing ? (
            <button type="button" className="button button--secondary" disabled={!milestoneId || !amount} onClick={() => setPreviewing(true)}>Preview request…</button>
          ) : (
            <div className="notice notice--info preview" role="region" aria-label="Invoice request preview">
              <p className="notice__title">Invoice request preview</p>
              <dl className="decision__facts">
                <div><dt>Milestone</dt><dd>{milestone?.name}</dd></div>
                <div><dt>Amount</dt><dd>{formatMoney(request.amount, request.currency)}</dd></div>
                <div><dt>Recipient</dt><dd>{balances.client_name} · {balances.recipient_email ?? 'no approved invoice email'}</dd></div>
                <div><dt>Agreement</dt><dd>Decided by the gateway (currently v{balances.version_no})</dd></div>
              </dl>
              <p className="notice__text">This asks the gateway for authorization. If allowed, the amount is reserved; no invoice is sent until you click “Create & send”.</p>
              <div className="form__buttons">
                <button type="button" className="button button--ghost" onClick={() => setPreviewing(false)} disabled={busy}>Edit</button>
                <button type="button" className="button" onClick={submit} disabled={busy}>{busy ? 'Checking…' : 'Submit to gateway'}</button>
              </div>
            </div>
          )}
        </>
      )}
      {error && <p className="form__error" role="alert">{error.message}</p>}
      {decision && <DecisionCard decision={decision} />}

      {isInvoicer && (
        <div className="agent">
          <p className="approvals__title">Payment Agent (AI)</p>
          <p className="muted">
            Describe what to invoice. The agent can only prepare a request for the gateway. It cannot approve, send or
            pay anything, and it never sees PayPal.
          </p>
          <form className="memory-search" onSubmit={askAgent}>
            <label className="visually-hidden" htmlFor="agent-q">Message to the Payment Agent</label>
            <input id="agent-q" className="input" placeholder="e.g. Invoice the design milestone" value={agentText} onChange={(e) => setAgentText(e.target.value)} />
            <button type="submit" className="button button--secondary" disabled={busy || !agentText.trim()}>Ask agent</button>
          </form>
          {agentResult && (
            <div className="agent__result">
              <p className="agent__note"><span className="evidence__type">AI note · not a confirmation</span> {agentResult.agent_note}</p>
              {agentResult.tool_call && (
                <pre className="canonical-json">request_invoice({JSON.stringify(agentResult.tool_call.arguments, null, 2)})</pre>
              )}
              <p className="agent__outcome"><strong>Server result:</strong> {agentResult.outcome}</p>
              {agentResult.decision && <DecisionCard decision={agentResult.decision} compact />}
            </div>
          )}
        </div>
      )}
    </section>
  )
}
