// A technical term with a plain-language explanation on hover and keyboard focus.
export const GLOSSARY = {
  'frozen version': 'A numbered snapshot of the agreement that can never be edited. Changing terms means freezing a new version.',
  'hash': 'A fingerprint computed from the exact terms. If a single character changed, the fingerprint would be different.',
  'hash chain': 'Each version’s fingerprint includes the previous version’s fingerprint, so editing any stored version would be detected.',
  'authorization gateway': 'Fixed rules in code that compare every invoice request with the approved agreement and answer ALLOW or BLOCK. No AI takes part.',
  'approved by both': 'The freelancer and the client each approved the same version, separately, signed in as themselves.',
  'reservation': 'An allowed amount is set aside against the milestone so the same money cannot be invoiced twice.',
  'sandbox': 'PayPal’s and Braintree’s test environments. Everything behaves like the real service, but no real money moves.',
  'idempotency key': 'A unique label for one request, so a retry or double click can never create a second payment.',
}

export default function Term({ name, children }) {
  const tip = GLOSSARY[name]
  if (!tip) return children ?? name
  return (
    <span className="term" tabIndex={0} role="note" aria-label={`${children ?? name}: ${tip}`}>
      <span aria-hidden="true">{children ?? name}</span>
      <span className="term__tip" aria-hidden="true">{tip}</span>
    </span>
  )
}

// One-line explanation at the top of each workspace section.
export function SectionIntro({ title, children, aside }) {
  return (
    <header className="section-intro">
      <div>
        <h2 className="section-intro__title">{title}</h2>
        <p className="section-intro__text">{children}</p>
      </div>
      {aside && <div className="section-intro__aside">{aside}</div>}
    </header>
  )
}
