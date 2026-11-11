import { apiGet, apiRequest } from './client.js'

const base = (projectId) => `/api/projects/${encodeURIComponent(projectId)}/draft`

// Every write after creation names the revision it was based on. If someone
// else saved in between, the backend answers 409 REVISION_CONFLICT and nothing
// is changed. Callers must never retry a 409 automatically.
const ifMatch = (revision) => ({ 'If-Match': `"${revision}"` })

// Resolves to null when the project has no draft yet.
export async function getDraft(projectId, opts) {
  try {
    return await apiGet(base(projectId), opts)
  } catch (err) {
    if (err.code === 'DRAFT_NOT_FOUND') return null
    throw err
  }
}

export const createDraft = (projectId, body) => apiRequest('POST', base(projectId), { body })

export const saveDraft = (projectId, body, revision) =>
  apiRequest('PUT', base(projectId), { body, headers: ifMatch(revision) })

// Replaces the total with the backend's milestone sum. Only call after the
// person explicitly confirmed it.
export const applyMilestoneSum = (projectId, revision) =>
  apiRequest('POST', `${base(projectId)}/apply-milestone-sum`, { body: { confirm: true }, headers: ifMatch(revision) })

// Marks AI-proposed values as reviewed by a person. Not an approval.
export const reviewAiFields = (projectId, revision) =>
  apiRequest('POST', `${base(projectId)}/review-ai-fields`, { headers: ifMatch(revision) })
