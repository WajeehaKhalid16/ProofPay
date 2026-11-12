import { apiGet, apiRequest } from './client.js'

const base = (projectId) => `/api/projects/${encodeURIComponent(projectId)}`

export const listMemories = (projectId, statuses, opts) => {
  const params = new URLSearchParams()
  for (const s of statuses ?? []) params.append('status', s)
  return apiGet(`${base(projectId)}/memories?${params}`, opts).then((r) => r.memories)
}
export const searchMemories = (projectId, q) =>
  apiGet(`${base(projectId)}/memories/search?${new URLSearchParams({ q })}`).then((r) => r.results)
export const memoryHistory = (projectId, id) => apiGet(`${base(projectId)}/memories/${encodeURIComponent(id)}/history`)
export const extractMemories = (projectId) => apiRequest('POST', `${base(projectId)}/memories/extract`, { timeoutMs: 130000 })
export const reviewMemories = (projectId, accept, reject) =>
  apiRequest('POST', `${base(projectId)}/memories/review`, { body: { accept, reject } }).then((r) => r.memories)

export const askAssistant = (projectId, question) =>
  apiRequest('POST', `${base(projectId)}/assistant/ask`, { body: { question }, timeoutMs: 130000 })
export const listTurns = (projectId, opts) => apiGet(`${base(projectId)}/assistant/turns`, opts).then((r) => r.turns)
export const turnEvidence = (projectId, turnId) =>
  apiGet(`${base(projectId)}/assistant/turns/${encodeURIComponent(turnId)}/evidence`).then((r) => r.evidence)
