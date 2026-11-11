import { apiGet, apiRequest } from './client.js'

export const getAIStatus = (opts) => apiGet('/api/ai/status', opts)

// Local models can be slow; allow up to ~2 minutes (backend default timeout is 120 s).
export const proposeTerms = (projectId) =>
  apiRequest('POST', `/api/projects/${encodeURIComponent(projectId)}/extraction`, { timeoutMs: 130000 })
