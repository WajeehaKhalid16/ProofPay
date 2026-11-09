import StatusPill from './StatusPill.jsx'

const DESCRIPTIONS = {
  checking: 'Contacting the ProofPay API at /api/health.',
  connected: 'The ProofPay API answered the health check.',
  unavailable: 'The ProofPay API did not pass the health check.',
}

export default function BackendStatus({ health }) {
  const { status, error, checkedAt, retry } = health

  return (
    <section className="card" aria-labelledby="backend-status-title">
      <div className="card__head">
        <h2 id="backend-status-title" className="card__title">System status</h2>
        <StatusPill status={status} />
      </div>
      <p className="card__text">{DESCRIPTIONS[status]}</p>
      {status === 'unavailable' && (
        <>
          <p className="card__error">{error}</p>
          <p className="card__hint">
            Start the backend from the <code>backend</code> folder with{' '}
            <code>.venv\Scripts\python -m uvicorn app.main:app --reload</code>, then retry.
          </p>
        </>
      )}
      <div className="card__foot">
        <span className="muted">
          {checkedAt ? `Last checked ${checkedAt.toLocaleTimeString()}` : 'Not checked yet'}
        </span>
        <button type="button" className="button" onClick={retry} disabled={status === 'checking'}>
          {status === 'checking' ? 'Checking…' : 'Check again'}
        </button>
      </div>
    </section>
  )
}
