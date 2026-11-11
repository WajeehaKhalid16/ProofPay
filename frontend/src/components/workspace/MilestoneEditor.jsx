import { AiTag } from '../common/Field.jsx'
import { newMilestone } from '../../lib/draftForm.js'

export default function MilestoneEditor({ milestones, currency, errors, onChange }) {
  const update = (index, patch) =>
    onChange(milestones.map((m, i) => (i === index ? { ...m, ...patch, ai: undefined } : m)))
  const move = (index, delta) => {
    const next = [...milestones]
    const [item] = next.splice(index, 1)
    next.splice(index + delta, 0, item)
    onChange(next)
  }
  const remove = (index) => onChange(milestones.filter((_, i) => i !== index))

  return (
    <fieldset className="milestones">
      <legend className="field__label">Milestones</legend>
      {milestones.length === 0 && <p className="muted">No milestones yet.</p>}
      <ol className="milestones__list">
        {milestones.map((m, i) => {
          const err = (f) => errors[`milestones.${i}.${f}`]
          return (
            <li key={m.key} className="milestone">
              <div className="milestone__head">
                <span className="milestone__num">{i + 1}</span>
                {m.ai && <AiTag status={m.ai} />}
                <div className="milestone__tools">
                  <button type="button" className="icon-button" onClick={() => move(i, -1)} disabled={i === 0} aria-label={`Move milestone ${i + 1} up`}>
                    ↑
                  </button>
                  <button
                    type="button"
                    className="icon-button"
                    onClick={() => move(i, 1)}
                    disabled={i === milestones.length - 1}
                    aria-label={`Move milestone ${i + 1} down`}
                  >
                    ↓
                  </button>
                  <button type="button" className="icon-button icon-button--danger" onClick={() => remove(i)} aria-label={`Remove milestone ${i + 1}`}>
                    Remove
                  </button>
                </div>
              </div>
              <div className="milestone__grid">
                <div className="field">
                  <label className="field__label" htmlFor={`m-name-${m.key}`}>Name</label>
                  <input id={`m-name-${m.key}`} className="input" value={m.name} maxLength={200} onChange={(e) => update(i, { name: e.target.value })} />
                  {err('name') && <p className="field__error">{err('name')}</p>}
                </div>
                <div className="field">
                  <label className="field__label" htmlFor={`m-amount-${m.key}`}>Amount{currency ? ` (${currency})` : ''}</label>
                  <input
                    id={`m-amount-${m.key}`}
                    className="input input--money"
                    inputMode="decimal"
                    placeholder="0.00"
                    value={m.amount}
                    onChange={(e) => update(i, { amount: e.target.value })}
                  />
                  {(err('amount') || err('currency')) && <p className="field__error">{err('amount') || err('currency')}</p>}
                </div>
                <div className="field milestone__desc">
                  <label className="field__label" htmlFor={`m-desc-${m.key}`}>Deliverable / description</label>
                  <input id={`m-desc-${m.key}`} className="input" value={m.description} maxLength={2000} onChange={(e) => update(i, { description: e.target.value })} />
                  {err('description') && <p className="field__error">{err('description')}</p>}
                </div>
              </div>
              {err('id') && <p className="field__error">{err('id')}</p>}
            </li>
          )
        })}
      </ol>
      <button type="button" className="button button--secondary" onClick={() => onChange([...milestones, newMilestone()])}>
        Add milestone
      </button>
    </fieldset>
  )
}
