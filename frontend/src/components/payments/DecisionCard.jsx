import { openAudit } from '../../lib/audit.js'
import { formatDateTime, formatMoney } from '../../lib/format.js'
import { shortHash } from '../../lib/versionDiff.js'

// Shows one gateway decision exactly as the server recorded it.
export default function DecisionCard({ decision, compact = false }) {
  const allowed = decision.decision === 'ALLOW'
  return (
    <article className={`decision decision--${allowed ? 'allow' : 'block'}`}>
      <div className="decision__head">
        <span className={`decision__chip decision__chip--${allowed ? 'allow' : 'block'}`}>
          Gateway {allowed ? 'ALLOWED' : 'BLOCKED'}
        </span>
        <span className="decision__code">{decision.reason_code}</span>
        <span className="muted">{formatDateTime(decision.created_at)}</span>
        <button type="button" className="link-button" onClick={() => openAudit(decision.id)}>Audit trail</button>
      </div>
      <p className="decision__text">{decision.explanation}</p>
      {!allowed && (
        <p className="decision__why">Nothing can be sent or paid for a blocked request: it creates no invoice, and PayPal and Braintree are never contacted.</p>
      )}
      {allowed && !compact && (
        <p className="decision__why decision__why--allow">Allowed is not paid. The amount is reserved; a person still has to send or pay the invoice below.</p>
      )}
      <dl className="decision__facts">
        <div><dt>Requested</dt><dd>{decision.amount ? formatMoney(decision.amount, decision.currency) : '—'}</dd></div>
        <div><dt>Agreement</dt><dd>{decision.version_no ? `v${decision.version_no} · ${shortHash(decision.content_hash)}` : 'No approved version'}</dd></div>
        <div><dt>By</dt><dd>{decision.requested_by_name ?? '—'} {decision.source === 'payment_agent' ? '(via Payment Agent)' : ''}</dd></div>
      </dl>
      {!compact && decision.reason_codes.length > 1 && (
        <p className="muted">All failed rules: {decision.reason_codes.join(', ')}</p>
      )}
      {!compact && (
        <details className="decision__checks">
          <summary>Gateway checks ({decision.checks.filter((c) => c.passed).length}/{decision.checks.length} passed)</summary>
          <ul>
            {decision.checks.map((c, i) => (
              <li key={i} className={c.passed ? 'is-pass' : 'is-fail'}>
                <span>{c.passed ? '✓' : '✗'} {c.rule.replace(/_/g, ' ')}</span> <span className="muted">{c.detail}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </article>
  )
}
