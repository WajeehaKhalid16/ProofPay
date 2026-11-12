import { apiGet, apiRequest } from './client.js'

const base = (projectId) => `/api/projects/${encodeURIComponent(projectId)}/messages`

// Newest `limit` messages (older than `before`), oldest first, plus has_more.
export const listMessages = (projectId, { limit = 100, before, signal } = {}) => {
  const params = new URLSearchParams({ limit: String(limit) })
  if (before) params.set('before', String(before))
  return apiGet(`${base(projectId)}?${params}`, { signal })
}

// The author and role come from the session on the server.
export const postMessage = (projectId, content) => apiRequest('POST', base(projectId), { body: { content } })
