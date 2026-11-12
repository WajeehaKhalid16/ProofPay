const STEPS = [
  { title: 'Discuss', text: 'Freelancer and client agree on scope, milestones and price in one shared conversation.', available: true },
  { title: 'Draft', text: 'AI proposes structured terms. People edit them; code validates the numbers.', available: true },
  { title: 'Freeze and approve', text: 'A draft is frozen into a hashed version. It is agreed only when both parties approve that exact version.', available: true },
  { title: 'Remember and ask', text: 'Memory and answers cite their sources. Only approved versions are treated as agreed terms.', available: true },
  { title: 'Enforce', text: 'A deterministic gateway checks every invoice request against the approved version before anything reaches PayPal Sandbox.', available: true },
]

export default function HowItWorks() {
  return (
    <section className="card" aria-labelledby="how-title">
      <h2 id="how-title" className="card__title">How it works</h2>
      <ol className="steps steps--stacked">
        {STEPS.map((step, i) => (
          <li key={step.title} className="steps__item">
            <span className="steps__num" aria-hidden="true">{i + 1}</span>
            <div>
              <p className="steps__title">
                {step.title}
                {!step.available && <span className="steps__soon">Coming later</span>}
              </p>
              <p className="steps__text">{step.text}</p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}
