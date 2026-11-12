// Field-by-field comparison of two frozen version snapshots (display only).
// Amounts are compared as the exact canonical strings the backend stored;
// nothing is parsed or calculated here.

const LABELS = {
  title: 'Title',
  scope: 'Scope',
  currency: 'Currency',
  total_amount: 'Total',
  revision_allowance: 'Revisions',
  additional_terms: 'Additional terms',
  deliverables: 'Deliverables',
}

const show = (value) => (value === null || value === undefined || value === '' ? '—' : String(value))

export function diffTerms(before, after) {
  const changes = []
  for (const field of ['title', 'scope', 'currency', 'total_amount', 'revision_allowance', 'additional_terms']) {
    if (show(before?.[field]) !== show(after?.[field])) {
      changes.push({ field: LABELS[field], before: show(before?.[field]), after: show(after?.[field]) })
    }
  }
  const delivBefore = (before?.deliverables ?? []).join('; ')
  const delivAfter = (after?.deliverables ?? []).join('; ')
  if (delivBefore !== delivAfter) changes.push({ field: LABELS.deliverables, before: show(delivBefore), after: show(delivAfter) })

  const mb = before?.milestones ?? []
  const ma = after?.milestones ?? []
  const count = Math.max(mb.length, ma.length)
  for (let i = 0; i < count; i++) {
    const b = mb[i]
    const a = ma[i]
    const label = `Milestone ${i + 1}`
    if (!b) changes.push({ field: label, before: '—', after: `${a.name}: ${a.amount ?? '—'}` })
    else if (!a) changes.push({ field: label, before: `${b.name}: ${b.amount ?? '—'}`, after: '— (removed)' })
    else {
      if (b.name !== a.name) changes.push({ field: `${label} name`, before: b.name, after: a.name })
      if (show(b.amount) !== show(a.amount)) changes.push({ field: `${label} amount`, before: show(b.amount), after: show(a.amount) })
      if (show(b.description) !== show(a.description)) {
        changes.push({ field: `${label} description`, before: show(b.description), after: show(a.description) })
      }
    }
  }
  return changes
}

export const STATUS_LABELS = {
  awaiting_approvals: 'Awaiting approvals',
  partially_approved: 'Partially approved',
  fully_approved: 'Fully approved',
  superseded: 'Superseded',
}

export const EVIDENCE_LABELS = {
  message: 'Conversation message',
  memory: 'AI-extracted memory',
  draft: 'Draft (not approved)',
  version: 'Frozen version',
  approval: 'Approval record',
}

export const shortHash = (hash) => (hash ? `${hash.slice(0, 10)}…${hash.slice(-6)}` : '—')
