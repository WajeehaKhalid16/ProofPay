import { apiGet, apiRequest } from './client.js'

const base = (projectId) => `/api/projects/${encodeURIComponent(projectId)}/messages`

export const listMessages = (projectId, opts) => apiGet(base(projectId), opts).then((r) => r.messages)
export const postMessage = (projectId, role, content) =>
  apiRequest('POST', base(projectId), { body: { role, content } })
