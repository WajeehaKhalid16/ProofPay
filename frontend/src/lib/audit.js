// Display helpers for the verification and audit views. Pure functions only.

export const SOURCE_LABELS = {
  project: 'Project',
  identity: 'Identity',
  draft: 'Draft',
  agreement: 'Agreement version',
  approval: 'Approval',
  gateway: 'Gateway decision',
  invoice: 'Invoice operation',
  paypal_webhook: 'PayPal webhook (verified)',
  memory: 'Memory (context only)',
}

export const RULE_LABELS = {
  idempotency: 'Idempotency key not reused',
  requester_role: 'Requested by the invoicer (freelancer)',
  approved_version: 'A version approved by both parties exists',
  hash_chain: 'Agreement hash chain verifies',
  milestone_exists: 'Milestone is in the approved version',
  currency: 'Currency matches the approved currency',
  amount_valid: 'Amount is valid for the currency',
  payee: 'Recipient is the approved client',
  recipient_details: 'Approved invoice email exists',
  milestone_amount: 'Within the approved milestone amount',
  milestone_balance: 'Within the milestone balance remaining',
  agreement_total: 'Within the approved total',
  agreement_balance: 'Within the agreement balance remaining',
  request_schema: 'Request is well formed',
}

export const ruleLabel = (rule) => RULE_LABELS[rule] ?? rule.replace(/_/g, ' ')

// Version labels that keep "latest frozen" and "authoritative" apart.
export function versionBadges(version) {
  const badges = []
  if (version.is_latest_fully_approved) badges.push({ key: 'authoritative', text: 'Authoritative (latest fully approved)' })
  if (version.is_latest_frozen && !version.is_latest_fully_approved) badges.push({ key: 'latest', text: 'Latest frozen, not yet agreed' })
  if (version.is_latest_frozen && version.is_latest_fully_approved) badges.push({ key: 'latest', text: 'Latest frozen' })
  return badges
}

// A local test server stands in for PayPal during development. Its data must never read as PayPal's.
export const isLocalTestServer = (paypalStatus) => paypalStatus?.target === 'local_test_server'
export const isLocalTarget = (apiTarget) => typeof apiTarget === 'string' && apiTarget.startsWith('LOCAL TEST SERVER')
export const providerLinkLabel = (local) => (local ? 'Open link from the local test server (not PayPal)' : 'Open in PayPal Sandbox')

export function statusSourceLabel(paypal) {
  if (paypal && isLocalTarget(paypal.api_target)) return 'Local test server (not PayPal)'

  if (!paypal) return 'No invoice'
  if (paypal.status_source === 'paypal') return `Read from PayPal${paypal.last_synced_at ? '' : ' at creation'}`
  return 'Local ProofPay status (not yet confirmed by PayPal)'
}

// Backend export URL: JSON is the whole audit; CSV is one table.
export function exportPath(projectId, format, table) {
  const base = `/api/projects/${encodeURIComponent(projectId)}/audit/export`
  return format === 'csv' ? `${base}?format=csv&table=${encodeURIComponent(table)}` : `${base}?format=json`
}

// Ask the workspace to show the Audit tab focused on one decision.
export const AUDIT_EVENT = 'proofpay:open-audit'
export function openAudit(decisionId, target = globalThis) {
  target.dispatchEvent(new CustomEvent(AUDIT_EVENT, { detail: { decisionId } }))
}

export function triggerDownload({ blob, filename }, doc = globalThis.document, url = globalThis.URL) {
  const href = url.createObjectURL(blob)
  const a = doc.createElement('a')
  a.href = href
  a.download = filename
  doc.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => url.revokeObjectURL(href), 1000)
}
