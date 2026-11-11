import StatusPill from './StatusPill.jsx'

export default function Header({ health }) {
  return (
    <header className="header">
      <div className="container header__inner">
        <a className="brand" href="#/" aria-label="ProofPay home">
          <span className="brand__mark" aria-hidden="true">P</span>
          <span className="brand__name">ProofPay</span>
        </a>
        <div className="header__meta">
          <span className="env-tag">Sandbox prototype</span>
          <StatusPill status={health.status} />
        </div>
      </div>
    </header>
  )
}
