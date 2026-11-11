const AI_LABELS = {
  ai_proposed: {
    text: 'AI-proposed',
    title: 'Copied from an AI proposal and not yet reviewed or edited by a person.',
  },
  ai_reviewed: {
    text: 'AI · reviewed',
    title: 'Came from an AI proposal and was marked reviewed by a person. This is not approval.',
  },
}

export function AiTag({ status = 'ai_proposed' }) {
  const label = AI_LABELS[status]
  if (!label) return null
  return (
    <span className={`ai-tag ai-tag--${status}`} title={label.title}>
      {label.text}
    </span>
  )
}

export default function Field({ label, htmlFor, error, ai, hint, children }) {
  return (
    <div className={`field${error ? ' field--error' : ''}`}>
      <label className="field__label" htmlFor={htmlFor}>
        {label}
        {ai && <AiTag status={ai} />}
      </label>
      {children}
      {hint && !error && <p className="field__hint">{hint}</p>}
      {error && <p className="field__error">{error}</p>}
    </div>
  )
}
