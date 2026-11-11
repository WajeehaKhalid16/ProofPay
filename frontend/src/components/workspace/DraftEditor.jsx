import { useState } from 'react'
import Field from '../common/Field.jsx'
import { CURRENCIES, formatMoney } from '../../lib/format.js'
import DeliverablesEditor from './DeliverablesEditor.jsx'
import MilestoneEditor from './MilestoneEditor.jsx'

export default function DraftEditor({ form, setForm, errors, savedDraft, dirty, busy, onSave, onApplySum, onDiscard }) {
  const [confirmingSum, setConfirmingSum] = useState(false)
  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value, ai: { ...f.ai, [field]: undefined } }))

  const suggestion = savedDraft?.milestone_sum ?? null
  const sumDiffers = suggestion != null && suggestion !== savedDraft?.total_amount
  const canSuggest = savedDraft && !dirty && sumDiffers

  return (
    <form
      className="form"
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        onSave()
      }}
    >
      <Field label="Agreement title" htmlFor="d-title" error={errors.title} ai={form.ai.title}>
        <input id="d-title" className="input" value={form.title} maxLength={200} onChange={set('title')} />
      </Field>
      <Field label="Scope" htmlFor="d-scope" error={errors.scope} ai={form.ai.scope}>
        <textarea id="d-scope" className="input" rows={3} value={form.scope} maxLength={5000} onChange={set('scope')} />
      </Field>

      <DeliverablesEditor
        items={form.deliverables}
        ai={form.ai.deliverables}
        errors={errors}
        onChange={(deliverables) => setForm((f) => ({ ...f, deliverables, ai: { ...f.ai, deliverables: undefined } }))}
      />

      <div className="form__row form__row--3">
        <Field label="Currency" htmlFor="d-currency" error={errors.currency} ai={form.ai.currency}>
          <select id="d-currency" className="input" value={form.currency} onChange={set('currency')}>
            <option value="">Not set</option>
            {form.currency && !CURRENCIES.includes(form.currency) && <option value={form.currency}>{form.currency}</option>}
            {CURRENCIES.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
        </Field>
        <Field label="Total amount" htmlFor="d-total" error={errors.total_amount} ai={form.ai.total_amount}>
          <input
            id="d-total"
            className="input input--money"
            inputMode="decimal"
            placeholder="0.00"
            value={form.total_amount}
            onChange={set('total_amount')}
          />
        </Field>
        <Field label="Revisions included" htmlFor="d-revisions" error={errors.revision_allowance} ai={form.ai.revision_allowance} hint="Optional whole number">
          <input
            id="d-revisions"
            className="input"
            inputMode="numeric"
            value={form.revision_allowance}
            onChange={set('revision_allowance')}
          />
        </Field>
      </div>

      <MilestoneEditor
        milestones={form.milestones}
        currency={form.currency}
        errors={errors}
        onChange={(milestones) => setForm((f) => ({ ...f, milestones }))}
      />

      <div className="totals">
        <div>
          <p className="totals__label">Milestone sum (calculated by the backend from the last saved version)</p>
          <p className="totals__value">{savedDraft ? formatMoney(savedDraft.milestone_sum, savedDraft.currency) : '—'}</p>
        </div>
        {!confirmingSum && (
          <button
            type="button"
            className="button button--secondary"
            onClick={() => setConfirmingSum(true)}
            disabled={busy || !canSuggest}
            title={dirty ? 'Save or discard your changes first' : !sumDiffers ? 'The total already equals the milestone sum' : undefined}
          >
            Use milestone sum as total…
          </button>
        )}
      </div>

      {confirmingSum && canSuggest && (
        <div className="notice notice--warn confirm-sum" role="alertdialog" aria-labelledby="confirm-sum-title">
          <p className="notice__title" id="confirm-sum-title">Change the agreement total?</p>
          <dl className="confirm-sum__grid">
            <dt>Current total</dt>
            <dd>{formatMoney(savedDraft.total_amount, savedDraft.currency)}</dd>
            <dt>Suggested (milestone sum)</dt>
            <dd>{formatMoney(suggestion, savedDraft.currency)}</dd>
          </dl>
          <p className="notice__text">
            This changes the proposed price of the agreement. Only apply it if both people meant the milestones to add
            up to the total. If the agreed price is the current total, fix the milestone amounts instead.
          </p>
          <div className="form__buttons">
            <button type="button" className="button button--ghost" onClick={() => setConfirmingSum(false)} disabled={busy}>
              Keep current total
            </button>
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={async () => {
                const ok = await onApplySum()
                if (ok) setConfirmingSum(false)
              }}
            >
              Apply {formatMoney(suggestion, savedDraft.currency)}
            </button>
          </div>
        </div>
      )}

      <Field label="Additional terms" htmlFor="d-terms" error={errors.additional_terms} ai={form.ai.additional_terms} hint="Optional">
        <textarea id="d-terms" className="input" rows={2} value={form.additional_terms} maxLength={5000} onChange={set('additional_terms')} />
      </Field>

      <div className="form__actions form__actions--sticky">
        <span className="muted">
          {dirty ? 'Unsaved changes' : savedDraft ? `All changes saved · revision ${savedDraft.revision}` : 'Not saved yet'}
        </span>
        <div className="form__buttons">
          {dirty && savedDraft && (
            <button type="button" className="button button--ghost" onClick={onDiscard} disabled={busy}>
              Discard changes
            </button>
          )}
          <button type="submit" className="button" disabled={busy || (!dirty && !!savedDraft)}>
            {busy ? 'Saving…' : 'Save draft'}
          </button>
        </div>
      </div>
    </form>
  )
}
