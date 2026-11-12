import { useEffect, useState } from 'react'
import { applyMilestoneSum, createDraft, getDraft, reviewAiFields, saveDraft } from '../../api/drafts.js'
import { useAsync } from '../../hooks/useAsync.js'
import { applyProposal, emptyForm, fromDraft, hasUnsavedChanges, needsConfirmBeforeProposal, toBody } from '../../lib/draftForm.js'
import { fieldErrorMap } from '../../lib/format.js'
import { EmptyState, ErrorNotice, Loading } from '../common/States.jsx'
import DraftEditor from './DraftEditor.jsx'
import ExtractionPanel from './ExtractionPanel.jsx'
import FreezeControl from './FreezeControl.jsx'
import ValidationIssues from './ValidationIssues.jsx'

export default function DraftPanel({ projectId, reloadKey = 0, onConversationChanged, onFrozen }) {
  const draft = useAsync((signal) => getDraft(projectId, { signal }), [projectId, reloadKey])
  const [form, setForm] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  // Reset the editor whenever fresh server data arrives.
  useEffect(() => {
    if (draft.data) setForm(fromDraft(draft.data))
  }, [draft.data])

  const dirty = form != null && (draft.data ? hasUnsavedChanges(form, draft.data) : true)
  const errors = fieldErrorMap(error?.fields)
  const conflict = error?.code === 'REVISION_CONFLICT'
  const hasUnreviewedAi = draft.data && Object.values(draft.data.provenance ?? {}).some((p) => p.source === 'ai_proposed')

  // Runs one write. On failure the editor keeps the person's edits; a 409 is
  // shown as a conflict and is never retried automatically.
  async function run(action) {
    setBusy(true)
    setError(null)
    try {
      draft.setData(await action())
      return true
    } catch (err) {
      setError(err)
      return false
    } finally {
      setBusy(false)
    }
  }

  const save = () =>
    run(() => (draft.data ? saveDraft(projectId, toBody(form), draft.data.revision) : createDraft(projectId, toBody(form))))
  const applySum = () => run(() => applyMilestoneSum(projectId, draft.data.revision))
  const markReviewed = () => run(() => reviewAiFields(projectId, draft.data.revision))

  function loadProposal(proposal, proposalId) {
    if (
      needsConfirmBeforeProposal(form, draft.data) &&
      !window.confirm('Loading the AI proposal will replace some of your unsaved changes in the editor. Continue?')
    ) {
      return
    }
    setError(null)
    setForm((f) => applyProposal(f ?? emptyForm(), proposal, proposalId))
  }

  function loadLatest() {
    setError(null)
    draft.reload()
  }

  return (
    <div className="stack">
      <section className="card" aria-labelledby="draft-title">
        <div className="card__head">
          <h2 id="draft-title" className="card__title">Agreement draft</h2>
          <span className="badge badge--draft" title="Drafts carry no payment authority">
            Status: draft · not approved
          </span>
        </div>

        {draft.loading && !draft.data && form == null && <Loading label="Loading draft…" />}
        {draft.error && <ErrorNotice error={draft.error} onRetry={draft.reload} title="Could not load the draft" />}

        {!draft.loading && !draft.error && form == null && (
          <EmptyState
            title="No draft yet"
            action={
              <button type="button" className="button" onClick={() => setForm(emptyForm())}>
                Start a blank draft
              </button>
            }
          >
            Write the terms yourself, or ask the AI below to propose terms from the conversation.
          </EmptyState>
        )}

        {form && (
          <>
            {draft.data?.origin === 'ai_assisted' && (
              <div className="draft-origin">
                <p>
                  Some saved values came from an AI proposal (recorded by the server). Values tagged AI-proposed have not
                  been edited or reviewed by a person yet. Reviewing them is not approval.
                </p>
                {hasUnreviewedAi && (
                  <button type="button" className="button button--secondary" onClick={markReviewed} disabled={busy || dirty}>
                    Mark AI-proposed values as reviewed
                  </button>
                )}
              </div>
            )}

            {conflict && (
              <div className="notice notice--error" role="alert">
                <p className="notice__title">Someone else changed this draft</p>
                <p className="notice__text">{error.message}</p>
                <p className="notice__text">
                  Your edits are still in the editor but were not saved. Copy anything you need, then load the latest
                  version and apply your changes again.
                </p>
                <button type="button" className="button button--secondary" onClick={loadLatest}>
                  Load latest version (discards your unsaved edits)
                </button>
              </div>
            )}

            {error && !conflict && (
              <div className="notice notice--error" role="alert">
                <p className="notice__title">Not saved</p>
                <p className="notice__text">{error.message}</p>
                {error.fields?.length > 0 && (
                  <ul className="issue-list">
                    {error.fields.map((f, i) => (
                      <li key={i}>
                        <span className="issue-list__code">{f.field}</span> {f.message}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            <DraftEditor
              form={form}
              setForm={setForm}
              errors={errors}
              savedDraft={draft.data}
              dirty={dirty}
              busy={busy || conflict}
              onSave={save}
              onApplySum={applySum}
              onDiscard={() => {
                setError(null)
                setForm(fromDraft(draft.data))
              }}
            />
            {draft.data && <ValidationIssues validation={draft.data.validation} dirty={dirty} />}
            {draft.data && <FreezeControl projectId={projectId} draft={draft.data} dirty={dirty} onFrozen={onFrozen} />}
          </>
        )}
      </section>

      <ExtractionPanel projectId={projectId} onApply={loadProposal} onExtracted={onConversationChanged} />
    </div>
  )
}
