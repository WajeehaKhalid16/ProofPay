// Editor state for an agreement draft. Everything is kept as strings exactly
// as typed; the backend parses, validates and normalizes all money values.
//
// `ai` flags are display hints only: 'ai_proposed' or 'ai_reviewed'. They come
// from the server's stored provenance (after a save) or from a just-loaded AI
// proposal (before a save). The server decides provenance on save by comparing
// values with the stored proposal named in `sourceProposalId`; the browser
// never sends provenance labels.

let counter = 0
const key = () => `k${++counter}`

const SCALARS = ['title', 'scope', 'currency', 'total_amount', 'revision_allowance', 'additional_terms']
const AI_SOURCES = new Set(['ai_proposed', 'ai_reviewed'])

export function emptyForm() {
  return {
    title: '',
    scope: '',
    currency: '',
    total_amount: '',
    revision_allowance: '',
    additional_terms: '',
    deliverables: [],
    milestones: [],
    ai: {},
    sourceProposalId: null,
  }
}

function aiSource(provenance, fieldKey) {
  const source = provenance?.[fieldKey]?.source
  return AI_SOURCES.has(source) ? source : undefined
}

function strongest(...sources) {
  if (sources.includes('ai_proposed')) return 'ai_proposed'
  if (sources.includes('ai_reviewed')) return 'ai_reviewed'
  return undefined
}

export function fromDraft(draft) {
  const p = draft.provenance ?? {}
  const ai = {}
  for (const field of [...SCALARS, 'deliverables']) {
    const s = aiSource(p, field)
    if (s) ai[field] = s
  }
  return {
    title: draft.title,
    scope: draft.scope,
    currency: draft.currency ?? '',
    total_amount: draft.total_amount ?? '',
    revision_allowance: draft.revision_allowance == null ? '' : String(draft.revision_allowance),
    additional_terms: draft.additional_terms,
    deliverables: draft.deliverables.map((value) => ({ key: key(), value })),
    milestones: draft.milestones.map((m) => ({
      key: key(),
      id: m.id,
      name: m.name,
      description: m.description,
      amount: m.amount ?? '',
      ai: strongest(
        aiSource(p, `milestones.${m.id}.name`),
        aiSource(p, `milestones.${m.id}.description`),
        aiSource(p, `milestones.${m.id}.amount`),
      ),
    })),
    ai,
    sourceProposalId: null,
  }
}

// Load an AI proposal into the editor. Only values the AI actually proposed
// replace existing ones; when the proposal has milestones they replace the
// editor's milestones. Nothing is saved until the person clicks Save.
export function applyProposal(form, proposal, proposalId) {
  const next = { ...form, ai: { ...form.ai }, sourceProposalId: proposalId }
  for (const field of SCALARS) {
    const value = proposal[field]
    if (value != null && value !== '') {
      next[field] = String(value)
      next.ai[field] = 'ai_proposed'
    }
  }
  if (proposal.deliverables.length) {
    next.deliverables = proposal.deliverables.map((value) => ({ key: key(), value }))
    next.ai.deliverables = 'ai_proposed'
  }
  if (proposal.milestones.length) {
    next.milestones = proposal.milestones.map((m) => ({
      key: key(),
      name: m.name ?? '',
      description: m.description ?? '',
      amount: m.amount ?? '',
      ai: 'ai_proposed',
    }))
  }
  return next
}

export function newDeliverable() {
  return { key: key(), value: '' }
}

export function newMilestone() {
  return { key: key(), name: '', description: '', amount: '', ai: undefined }
}

const blankToNull = (v) => (v.trim() === '' ? null : v.trim())

export function toBody(form) {
  const revision = form.revision_allowance.trim()
  return {
    title: form.title,
    scope: form.scope,
    deliverables: form.deliverables.map((d) => d.value.trim()).filter(Boolean),
    currency: blankToNull(form.currency),
    total_amount: blankToNull(form.total_amount),
    // Whole numbers are sent as numbers; anything else is sent as typed so the
    // backend rejects it with a clear error instead of the browser guessing.
    revision_allowance: revision === '' ? null : /^[0-9]+$/.test(revision) ? Number(revision) : revision,
    additional_terms: form.additional_terms,
    milestones: form.milestones.map((m) => ({
      ...(m.id ? { id: m.id } : {}),
      name: m.name,
      description: m.description,
      amount: blankToNull(m.amount),
    })),
    source_proposal_id: form.sourceProposalId ?? null,
  }
}

// The editor's baseline: the saved draft, or an empty form when nothing is saved.
export function baselineFor(savedDraft) {
  return savedDraft ? fromDraft(savedDraft) : emptyForm()
}

// True when the editor holds content that differs from its baseline.
export function hasUnsavedChanges(form, savedDraft) {
  if (form == null) return false
  if (!savedDraft) {
    // Nothing saved yet: any typed content counts as unsaved work.
    const { source_proposal_id: _ignored, ...content } = toBody(form)
    const { source_proposal_id: _ignored2, ...empty } = toBody(emptyForm())
    return JSON.stringify(content) !== JSON.stringify(empty)
  }
  return JSON.stringify(toBody(form)) !== JSON.stringify(toBody(baselineFor(savedDraft)))
}

// Loading a proposal replaces editor values. Ask first whenever that would
// discard anything the person typed and has not saved.
export function needsConfirmBeforeProposal(form, savedDraft) {
  return hasUnsavedChanges(form, savedDraft)
}
