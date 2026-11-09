import BackendStatus from '../components/BackendStatus.jsx'
import WorkspaceShell from '../components/WorkspaceShell.jsx'

const PRINCIPLES = [
  'AI can propose and explain. It cannot authorize a payment.',
  'Only an agreement version approved by both parties sets payment limits.',
  'A deterministic gateway makes every allow or block decision, in code.',
]

export default function HomePage({ health }) {
  return (
    <>
      <section className="hero">
        <div className="container">
          <p className="eyebrow">Agreement-bound payments</p>
          <h1 className="hero__title">AI agents can request invoices. They cannot exceed what both sides approved.</h1>
          <p className="hero__lead">
            ProofPay turns an agreement that a freelancer and a client have both approved into
            enforceable limits. Every invoice request is checked against the latest approved
            version before anything reaches PayPal.
          </p>
        </div>
      </section>

      <div className="container layout">
        <WorkspaceShell />
        <aside className="layout__side">
          <BackendStatus health={health} />
          <section className="card" aria-labelledby="principles-title">
            <h2 id="principles-title" className="card__title">Boundaries</h2>
            <ul className="principles">
              {PRINCIPLES.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          </section>
        </aside>
      </div>
    </>
  )
}
