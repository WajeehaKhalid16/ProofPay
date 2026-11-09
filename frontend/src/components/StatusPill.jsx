const LABELS = {
  checking: 'Checking backend',
  connected: 'Backend connected',
  unavailable: 'Backend unavailable',
}

export default function StatusPill({ status }) {
  return (
    <span className={`status-pill status-pill--${status}`} role="status" aria-live="polite">
      <span className="status-pill__dot" aria-hidden="true" />
      {LABELS[status]}
    </span>
  )
}
