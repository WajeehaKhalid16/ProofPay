import { apiGet, apiRequest } from './client.js'

export const listProjects = (opts) => apiGet('/api/projects', opts).then((r) => r.projects)
export const getProject = (id, opts) => apiGet(`/api/projects/${encodeURIComponent(id)}`, opts)
export const createProject = (body) => apiRequest('POST', '/api/projects', { body })
