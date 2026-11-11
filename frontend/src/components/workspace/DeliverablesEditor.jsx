import { AiTag } from '../common/Field.jsx'
import { newDeliverable } from '../../lib/draftForm.js'

// The deliverables list has one provenance value for the whole list.
export default function DeliverablesEditor({ items, ai, errors, onChange }) {
  const update = (index, value) => onChange(items.map((d, i) => (i === index ? { ...d, value } : d)))
  const remove = (index) => onChange(items.filter((_, i) => i !== index))

  return (
    <fieldset className="deliverables">
      <legend className="field__label">
        Deliverables {ai && <AiTag status={ai} />}
      </legend>
      {items.length === 0 && <p className="muted">No deliverables listed.</p>}
      <ul className="deliverables__list">
        {items.map((d, i) => (
          <li key={d.key} className="deliverables__item">
            <label className="visually-hidden" htmlFor={`d-${d.key}`}>Deliverable {i + 1}</label>
            <input id={`d-${d.key}`} className="input" value={d.value} maxLength={500} onChange={(e) => update(i, e.target.value)} />
            <button type="button" className="icon-button icon-button--danger" onClick={() => remove(i)} aria-label={`Remove deliverable ${i + 1}`}>
              Remove
            </button>
            {errors[`deliverables.${i}`] && <p className="field__error">{errors[`deliverables.${i}`]}</p>}
          </li>
        ))}
      </ul>
      {errors.deliverables && <p className="field__error">{errors.deliverables}</p>}
      <button type="button" className="button button--secondary" onClick={() => onChange([...items, newDeliverable()])}>
        Add deliverable
      </button>
    </fieldset>
  )
}
