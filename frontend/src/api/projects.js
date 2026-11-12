import { apiGet, apiRequest } from './client.js'

export const getProject = (id, opts) => apiGet(`/api/projects/${encodeURIComponent(id)}`, opts)

// Returns { project, access_keys: { freelancer, client }, notice }. Keys are shown once.
export const createProject = (body) => apiRequest('POST', '/api/projects', { body })

// Exchanges an access key for a session token. Never attaches the tab's token.
export const signIn = (accessKey) => apiRequest('POST', '/api/sessions', { body: { access_key: accessKey } })

export const currentSession = (opts) => apiGet('/api/session', opts)
export const signOut = () => apiRequest('DELETE', '/api/session')
