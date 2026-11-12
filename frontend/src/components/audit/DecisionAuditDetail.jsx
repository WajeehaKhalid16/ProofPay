import { getDecisionAudit } from '../../api/audit.js'
import { useAsync } from '../../hooks/useAsync.js'
import { isLocalTarget, providerLinkLabel, ruleLabel, statusSourceLabel } from '../../lib/audit.js'
import { formatDateTime, formatMoney } from '../../lib/format.js'
import { STATE_LABELS } from '../../lib/payments.js'
import { ErrorNotice, Loading } from '../common/States.jsx'

const isHttps = (url) => typeof url === 'string' && url.startsWith('https://')

// Full audit trail of one gateway decision, read from the backend.
export default function DecisionAuditDetail({ projectId, decisionId, onShowVersion }) {
  const data = useAsync(() => getDecisionAudit(projectId, decisionId), [projectId, decisionId])
  if (data.loading && !data.data) return <div className="version-detail"><Loading label="Loading audit trail…" /></div>
  if (data.error) return <div className="version-detail"><ErrorNotice error={data.error} onRetry={data.reload} /></div>
  const { decision: d, version: v, condition: c, reservation: r, paypal: p, braintree: bt, operation_events: events } = data.data

  return (
    <div className="version-detail">
      <dl className="snapshot">
        <div><dt>Decision ID</dt><dd><code>{d.id}</code></dd></div>
        <div><dt>Decided</dt><dd>{formatDateTime(d.created_at)}</dd></div>
        <div><dt>Requested by</dt><dd>{d.requested_by_name ?? '—'} {d.source === 'payment_agent' ? '(via the Payment Agent)' : ''}</dd></div>
        <div><dt>Request</dt><dd>{d.amount ? formatMoney(d.amount, d.currency) : 'Invalid request'}{d.milestone_id ? ` · milestone ${d.milestone_id.slice(0, 8)}…` : ''} · key <code>{d.idempotency_key}</code></dd></div>
        <div><dt>Result</dt><dd><strong>{d.decision}</strong> · {d.reason_code}{d.reason_codes.length > 1 ? ` (also ${d.reason_codes.slice(1).join(', ')})` : ''}</dd></div>
        <div><dt>Explanation</dt><dd>{d.explanation}</dd></div>
        {d.duplicate_of && <div><dt>Duplicate of</dt><dd><code>{d.duplicate_of}</code></dd></div>}
      </dl>

      <div>
        <p className="approvals__title">Agreement used</p>
        {v ? (
          <p>
            <button type="button" className="link-button" onClick={() => onShowVersion?.(v.version_no)}>Version {v.version_no}</button>{' '}
            · {v.status.replace('_', ' ')} · hash <code>{v.content_hash}</code>
            <br />
            <span className="muted">
              Approvals: {v.approvals.map((a) => `${a.participant_name} (${a.role}) ${formatDateTime(a.created_at)}`).join('; ') || 'none'}
            </span>
          </p>
        ) : (
          <p className="muted">No approved version was available, so no agreement could authorize this request.</p>
        )}
      </div>

      {c && (
        <div>
          <p className="approvals__title">Approved conditions compared</p>
          <dl className="decision__facts">
            <div><dt>Milestone</dt><dd>{c.milestone_name ? `${c.milestone_name}: ${formatMoney(c.milestone_amount, c.currency)}` : 'Not in this version'}</dd></div>
            <div><dt>Total</dt><dd>{formatMoney(c.total_amount, c.currency)}</dd></div>
            <div><dt>Recipient</dt><dd>{c.client_name} · {c.recipient_email ?? 'no approved email'}</dd></div>
          </dl>
        </div>
      )}

      <div className="table-scroll">
        <table className="snapshot-milestones">
          <thead><tr><th>Gateway check</th><th>Result</th><th>Detail</th></tr></thead>
          <tbody>
            {d.checks.map((ch, i) => (
              <tr key={i} className={ch.passed ? 'check-pass' : 'check-fail'}>
                <td>{ruleLabel(ch.rule)}</td>
                <td>{ch.passed ? 'Pass' : 'Fail'}</td>
                <td>{ch.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {r ? (
        <div>
          <p className="approvals__title">Reservation and invoice</p>
          <dl className="decision__facts">
            <div><dt>Reserved</dt><dd>{formatMoney(r.amount, r.currency)} · {r.active ? 'active' : 'released'} · {r.explanation}</dd></div>
            <div><dt>Invoice state</dt><dd>{STATE_LABELS[r.state] ?? r.state}</dd></div>
            <div><dt>PayPal invoice</dt><dd>{p?.invoice_id ? <code>{p.invoice_id}</code> : 'Not created at PayPal'}{p?.status ? ` · ${p.status}` : ''}</dd></div>
            <div><dt>Created at</dt><dd>{p?.api_target ?? 'Not sent to any PayPal API yet'}</dd></div>
            <div><dt>Status source</dt><dd>{statusSourceLabel(p)}{p?.last_synced_at ? ` · synced ${formatDateTime(p.last_synced_at)}` : ''}</dd></div>
          </dl>
          {isHttps(p?.link) && <a className="invoice__link" href={p.link} target="_blank" rel="noreferrer noopener">{providerLinkLabel(isLocalTarget(p?.api_target))} ↗</a>}
          {bt && (
            <>
              <p className="approvals__title">Braintree Sandbox payment</p>
              <dl className="decision__facts">
                <div><dt>Transaction</dt><dd>{bt.transaction_id ? <code>{bt.transaction_id}</code> : 'No successful transaction'}{bt.status ? ` · ${bt.status}` : ''}</dd></div>
                <div><dt>Charged</dt><dd>{bt.paid_at ? formatDateTime(bt.paid_at) : '—'}{bt.last_synced_at ? ` · last read from Braintree ${formatDateTime(bt.last_synced_at)}` : ''}</dd></div>
                <div><dt>Authorized by</dt><dd>Gateway decision <code>{d.id}</code> ({d.decision})</dd></div>
              </dl>
              <div className="table-scroll">
                <table className="snapshot-milestones">
                  <thead><tr><th>When</th><th>Call</th><th>Result</th><th>Transaction</th><th>Amount</th><th>Response</th></tr></thead>
                  <tbody>
                    {bt.attempts.map((a, i) => (
                      <tr key={i} className={a.success ? 'check-pass' : 'check-fail'}>
                        <td>{formatDateTime(a.created_at)}</td>
                        <td>{a.kind}</td>
                        <td>{a.success ? 'Accepted' : 'Not charged'}</td>
                        <td>{a.transaction_id ?? '—'}{a.status ? ` · ${a.status}` : ''}</td>
                        <td>{a.amount ? formatMoney(a.amount, a.currency) : '—'}</td>
                        <td>{[a.processor_response_code, a.processor_response_text, a.message].filter(Boolean).join(' · ') || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          {events.length > 0 && (
            <ol className="memory__history">
              {events.map((e, i) => (
                <li key={i}>{formatDateTime(e.created_at)} · {e.from_state ?? '—'} → <strong>{e.to_state}</strong> ({e.event}){e.actor_name ? ` by ${e.actor_name}` : ''} {e.detail && <span className="muted">{e.detail}</span>}</li>
              ))}
            </ol>
          )}
        </div>
      ) : (
        <p className="muted">No reservation or invoice: the gateway blocked this request, so PayPal was never called.</p>
      )}
    </div>
  )
}
