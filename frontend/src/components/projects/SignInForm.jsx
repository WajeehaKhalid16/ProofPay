import { useState } from 'react'
import { signIn } from '../../api/projects.js'
import { workspaceHref } from '../../lib/routes.js'
import { fromSignIn, saveSession } from '../../lib/session.js'
import Field from '../common/Field.jsx'

export default function SignInForm() {
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const session = fromSignIn(await signIn(key.trim()))
      saveSession(session)
      setKey('')
      window.location.hash = workspaceHref(session.projectId, session.participantId)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="form" onSubmit={submit} noValidate>
      <Field label="Access key" htmlFor="signin-key" error={error?.message} hint="The ppk_… key you were given for one workspace.">
        <input id="signin-key" className="input" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" spellCheck="false" />
      </Field>
      <div className="form__actions">
        <button type="submit" className="button" disabled={busy || !key.trim()}>
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
      </div>
    </form>
  )
}
