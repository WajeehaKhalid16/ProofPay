import { apiGet, apiRequest } from './client.js'

// The browser only talks to ProofPay's backend. It never calls PayPal and
// never sends a decision: the gateway decides on the server.
const base = (projectId) => `/api/projects/${encodeURIComponent(projectId)}/payments`

export const getBalances = (projectId, opts) => apiGet(`${base(projectId)}/balances`, opts)
export const listDecisions = (projectId, opts) => apiGet(`${base(projectId)}/decisions`, opts).then((r) => r.decisions)
export const listInvoices = (projectId, opts) => apiGet(`${base(projectId)}/invoices`, opts).then((r) => r.invoices)
export const getInvoice = (projectId, id) => apiGet(`${base(projectId)}/invoices/${encodeURIComponent(id)}`)
export const requestInvoice = (projectId, request) => apiRequest('POST', `${base(projectId)}/requests`, { body: request })
export const submitInvoice = (projectId, id) =>
  apiRequest('POST', `${base(projectId)}/invoices/${encodeURIComponent(id)}/submit`, { body: { confirm: true }, timeoutMs: 60000 })
export const refreshInvoice = (projectId, id) =>
  apiRequest('POST', `${base(projectId)}/invoices/${encodeURIComponent(id)}/refresh`, { timeoutMs: 60000 })
export const cancelInvoice = (projectId, id) =>
  apiRequest('POST', `${base(projectId)}/invoices/${encodeURIComponent(id)}/cancel`, { body: { confirm: true }, timeoutMs: 60000 })
export const askPaymentAgent = (projectId, message) =>
  apiRequest('POST', `${base(projectId)}/agent`, { body: { message }, timeoutMs: 130000 })
export const paypalStatus = (opts) => apiGet('/api/paypal/status', opts)
export const braintreeStatus = (opts) => apiGet('/api/braintree/status', opts)
// The amount is never sent: the backend charges exactly what the gateway authorized.
export const payWithBraintree = (projectId, id, testCard) =>
  apiRequest('POST', `${base(projectId)}/invoices/${encodeURIComponent(id)}/braintree/pay`, { body: { confirm: true, test_card: testCard }, timeoutMs: 60000 })
export const refreshBraintree = (projectId, id) =>
  apiRequest('POST', `${base(projectId)}/invoices/${encodeURIComponent(id)}/braintree/refresh`, { timeoutMs: 60000 })
export const setBillingEmail = (email) => apiRequest('PUT', '/api/session/billing-email', { body: { billing_email: email || null } })
