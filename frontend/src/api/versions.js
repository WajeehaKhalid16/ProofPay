import { apiGet, apiRequest } from './client.js'

const base = (projectId) => `/api/projects/${encodeURIComponent(projectId)}`
const ifMatch = (revision) => ({ 'If-Match': `"${revision}"` })

export const listVersions = (projectId, opts) => apiGet(`${base(projectId)}/versions`, opts).then((r) => r.versions)
export const getVersion = (projectId, n, opts) => apiGet(`${base(projectId)}/versions/${n}`, opts)
export const verifyChain = (projectId, opts) => apiGet(`${base(projectId)}/versions/verify`, opts)
export const agreementStatus = (projectId, opts) => apiGet(`${base(projectId)}/agreement/status`, opts)

// Freezes the draft at `revision` into a new version. Only after explicit confirmation.
export const freezeDraft = (projectId, revision) =>
  apiRequest('POST', `${base(projectId)}/versions`, { body: { confirm: true }, headers: ifMatch(revision) })

// Approves exactly the version (and hash) the person was shown, in their own role.
export const approveVersion = (projectId, n, contentHash) =>
  apiRequest('POST', `${base(projectId)}/versions/${n}/approvals`, { body: { confirm: true, content_hash: contentHash } })

// Copies a frozen version's terms into the editable draft. The version never changes.
export const draftFromVersion = (projectId, n, revision) =>
  apiRequest('POST', `${base(projectId)}/draft/from-version/${n}`, { headers: ifMatch(revision) })
