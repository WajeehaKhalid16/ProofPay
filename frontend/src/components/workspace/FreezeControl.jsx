import { useState } from 'react'
import { freezeDraft } from '../../api/versions.js'

// Freezing turns the saved draft (at its current revision) into a new,
// read-only agreement version. It never approves anything.
export default function FreezeControl({ projectId, draft, dirty, onFrozen }) {
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [done, setDone] = useState(null)

  const blocked = dirty
    ? 'Save or discard your changes first.'
    : !draft.validation.is_complete
      ? 'Fix every problem in the checks above first.'
      : null

  async function freeze() {
    setBusy(true)
    setError(null)
    try {
      const version = await freezeDraft(projectId, draft.revision)
      setDone(version)
      setConfirming(false)
      onFrozen?.(version)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="freeze">
      <div className="freeze__row">
        <div>
          <p className="freeze__title">Freeze as a new agreement version</p>
          <p className="muted">
            Creates a read-only, hashed snapshot of revision {draft.revision}. Both parties must then approve that exact
            version. The draft stays editable.
          </p>
        </div>
        {!confirming && (
          <button type="button" className="button" disabled={Boolean(blocked) || busy} title={blocked ?? undefined} onClick={() => setConfirming(true)}>
            Freeze draft…
          </button>
        )}
      </div>
      {blocked && <p className="muted">{blocked}</p>}
      {confirming && !blocked && (
        <div className="notice notice--warn" role="alertdialog" aria-labelledby="freeze-confirm-title">
          <p className="notice__title" id="freeze-confirm-title">Freeze draft revision {draft.revision}?</p>
          <ul className="issue-list">
            <li>A new version is created. It can never be edited; later changes need another version.</li>
            <li>It is not agreed until both the freelancer and the client approve it.</li>
            <li>Approvals of earlier versions do not carry over.</li>
          </ul>
          <div className="form__buttons">
            <button type="button" className="button button--ghost" onClick={() => setConfirming(false)} disabled={busy}>Cancel</button>
            <button type="button" className="button" onClick={freeze} disabled={busy}>{busy ? 'Freezing…' : 'Freeze new version'}</button>
          </div>
        </div>
      )}
      {error && (
        <div className="notice notice--error" role="alert">
          <p className="notice__title">Not frozen</p>
          <p className="notice__text">{error.message}</p>
        </div>
      )}
      {done && !error && (
        <p className="notice notice--ok" role="status">
          Version {done.version_no} frozen. It is awaiting approval from both parties.
        </p>
      )}
    </div>
  )
}
