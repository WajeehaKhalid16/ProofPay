const STEPS = [
  { title: 'Discuss', text: 'Freelancer and client agree on scope, milestones and price in one shared conversation.' },
  { title: 'Extract', text: 'AI proposes structured terms. Code validates the numbers.' },
  { title: 'Approve', text: 'Both parties review and approve. Only then is a version frozen.' },
  { title: 'Enforce', text: 'Every invoice request is checked by a deterministic gateway before it reaches PayPal.' },
]

export default function WorkspaceShell() {
  return (
    <section className="card workspace" aria-labelledby="workspace-title">
      <div className="card__head">
        <h2 id="workspace-title" className="card__title">Shared workspace</h2>
        <span className="badge">Not yet available</span>
      </div>

      <div className="empty-state">
        <p className="empty-state__title">No agreement yet</p>
        <p className="empty-state__text">
          The conversation, extracted terms and approvals will appear here once the agreement
          workflow is built.
        </p>
      </div>

      <ol className="steps">
        {STEPS.map((step, i) => (
          <li key={step.title} className="steps__item">
            <span className="steps__num" aria-hidden="true">{i + 1}</span>
            <div>
              <p className="steps__title">{step.title}</p>
              <p className="steps__text">{step.text}</p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}
