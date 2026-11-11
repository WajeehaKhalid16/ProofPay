// Shows the backend's checks for the LAST SAVED version of the draft.
export default function ValidationIssues({ validation, dirty = false }) {
  if (!validation) return null
  const staleNote = dirty ? (
    <p className="notice__text">
      <strong>You have unsaved changes.</strong> These results describe the last saved version, not what is in the
      editor now.
    </p>
  ) : null

  if (validation.is_complete) {
    return (
      <div className={`notice ${dirty ? 'notice--info' : 'notice--ok'}`} role="status">
        <p className="notice__title">Saved draft: all checks pass</p>
        {staleNote}
        <p className="notice__text">
          The saved terms are complete and the milestones add up to the total. This is still a draft: nothing is
          approved and nothing can be invoiced.
        </p>
      </div>
    )
  }
  return (
    <div className="notice notice--warn">
      <p className="notice__title">Saved draft: {validation.issues.length} problem(s) to fix</p>
      {staleNote}
      <ul className="issue-list">
        {validation.issues.map((issue, i) => (
          <li key={`${issue.code}-${i}`}>
            <span className="issue-list__code">{issue.code}</span> {issue.message}
          </li>
        ))}
      </ul>
    </div>
  )
}
