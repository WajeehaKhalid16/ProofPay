import BackendStatus from '../components/BackendStatus.jsx'
import HowItWorks from '../components/HowItWorks.jsx'
import ProjectsPanel from '../components/projects/ProjectsPanel.jsx'

const PRINCIPLES = [
  'AI can propose and explain. It cannot authorize a payment.',
  'Only an agreement version approved by both parties will set payment limits (approval comes in a later phase).',
  'A deterministic gateway will make every allow or block decision, in code (not built yet).',
]

export default function HomePage({ health }) {
  return (
    <>
      <section className="hero">
        <div className="container">
          <p className="eyebrow">Agreement-bound payments</p>
          <h1 className="hero__title">AI agents can request invoices. They cannot exceed what both sides approved.</h1>
          <p className="hero__lead">
            ProofPay is being built to turn an agreement that a freelancer and a client have both
            approved into enforceable limits. When complete, every invoice request will be checked
            against the latest approved version before anything reaches PayPal. Today it supports
            shared workspaces and editable agreement drafts.
          </p>
        </div>
      </section>

      <div className="container layout">
        <ProjectsPanel />
        <aside className="layout__side">
          <BackendStatus health={health} />
          <HowItWorks />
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
