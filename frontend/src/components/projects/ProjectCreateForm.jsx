import { useState } from 'react'
import { createProject } from '../../api/projects.js'
import { fieldErrorMap } from '../../lib/format.js'
import Field from '../common/Field.jsx'

const EMPTY = { title: '', description: '', freelancer_name: '', client_name: '' }

// Creates the project and its two participants. The response carries the two
// one-time access keys, which the parent shows to the creator.
export default function ProjectCreateForm({ onCreated }) {
  const [values, setValues] = useState(EMPTY)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState(null)

  const errors = fieldErrorMap(error?.fields)
  const set = (name) => (e) => setValues((v) => ({ ...v, [name]: e.target.value }))

  async function submit(e) {
    e.preventDefault()
    setSubmitting(true)
    setError(null)
    try {
      const created = await createProject(values)
      setValues(EMPTY)
      onCreated(created)
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form className="form" onSubmit={submit} noValidate>
      <Field label="Project title" htmlFor="p-title" error={errors.title}>
        <input id="p-title" className="input" value={values.title} onChange={set('title')} maxLength={200} required />
      </Field>
      <Field label="Description" htmlFor="p-desc" error={errors.description} hint="Optional. A short summary of the work.">
        <textarea id="p-desc" className="input" rows={3} value={values.description} onChange={set('description')} maxLength={5000} />
      </Field>
      <div className="form__row">
        <Field label="Freelancer name" htmlFor="p-freelancer" error={errors.freelancer_name}>
          <input id="p-freelancer" className="input" value={values.freelancer_name} onChange={set('freelancer_name')} maxLength={100} required />
        </Field>
        <Field label="Client name" htmlFor="p-client" error={errors.client_name}>
          <input id="p-client" className="input" value={values.client_name} onChange={set('client_name')} maxLength={100} required />
        </Field>
      </div>
      {error && !error.fields?.length && <p className="form__error" role="alert">{error.message}</p>}
      <div className="form__actions">
        <button type="submit" className="button" disabled={submitting}>
          {submitting ? 'Creating…' : 'Create workspace'}
        </button>
      </div>
    </form>
  )
}
