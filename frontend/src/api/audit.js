import { exportPath } from '../lib/audit.js'
import { apiDownload, apiGet } from './client.js'

const base = (projectId) => `/api/projects/${encodeURIComponent(projectId)}`

export const getTimeline = (projectId, offset = 0, limit = 50, opts) =>
  apiGet(`${base(projectId)}/audit/timeline?offset=${offset}&limit=${limit}`, opts)
export const getDecisionAudit = (projectId, decisionId) =>
  apiGet(`${base(projectId)}/audit/decisions/${encodeURIComponent(decisionId)}`)
export const decisionsForVersion = (projectId, versionNo) =>
  apiGet(`${base(projectId)}/payments/decisions?version_no=${versionNo}`).then((r) => r.decisions)

// format: 'json' | 'csv'; table (csv only): 'decisions' | 'invoices' | 'versions' | 'timeline'
export const downloadExport = (projectId, format, table = 'decisions') => apiDownload(exportPath(projectId, format, table))
