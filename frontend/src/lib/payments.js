// Display helpers for invoice requests and invoices. No money arithmetic:
// every amount shown comes from the backend as a canonical decimal string.

export const STATE_LABELS = {
  AUTHORIZED: 'Gateway authorized · not yet at PayPal',
  CREATING: 'Creating at PayPal…',
  CREATED: 'Draft created at PayPal · not sent',
  SENDING: 'Sending…',
  SENT: 'Invoice sent · awaiting payment',
  PAID: 'Paid (reported by PayPal Sandbox)',
  FAILED: 'Failed at PayPal · reservation released',
  CANCELLED: 'Cancelled · reservation released',
  UNKNOWN: 'Outcome uncertain · needs reconciling',
}

export const STATE_TONE = {
  AUTHORIZED: 'info', CREATING: 'info', CREATED: 'warn', SENDING: 'info', SENT: 'warn',
  PAID: 'ok', FAILED: 'bad', CANCELLED: 'muted', UNKNOWN: 'bad',
}

// Which invoice actions make sense in each state (the backend still enforces them).
// `provider` is the operation's payment_provider: null, 'paypal' or 'braintree'.
export function invoiceActions(state, role, provider = null) {
  const invoicer = role === 'freelancer'
  const payer = role === 'client'
  // Once a Braintree payment has started, PayPal actions no longer apply to that invoice.
  const braintree = provider === 'braintree' && state !== 'AUTHORIZED'
  return {
    submit: !braintree && invoicer && ['AUTHORIZED', 'CREATED', 'UNKNOWN'].includes(state),
    submitLabel: state === 'UNKNOWN' ? 'Reconcile & finish' : state === 'CREATED' ? 'Send invoice' : 'Create & send',
    refresh: !braintree && ['CREATED', 'SENT', 'PAID', 'UNKNOWN'].includes(state),
    cancel: invoicer && (braintree ? false : ['AUTHORIZED', 'CREATED', 'SENT', 'UNKNOWN'].includes(state)),
    // Braintree Sandbox: only the client pays, and only an authorized invoice not sent to PayPal.
    braintreePay: payer && (state === 'AUTHORIZED' || (braintree && state === 'UNKNOWN')),
    braintreePayLabel: braintree && state === 'UNKNOWN' ? 'Check with Braintree & finish' : 'Pay with Braintree Sandbox…',
    braintreeRefresh: braintree && ['PAID', 'UNKNOWN'].includes(state),
  }
}

// The state label, naming the provider that actually reported it.
export function stateLabel(invoice) {
  if (invoice.payment_provider === 'braintree') {
    if (invoice.state === 'PAID') return `Paid in Braintree Sandbox · ${(invoice.braintree_status ?? '').replace(/_/g, ' ')}`.trim()
    if (invoice.state === 'CREATING') return 'Charging in Braintree Sandbox…'
    if (invoice.state === 'UNKNOWN') return 'Braintree outcome uncertain · needs checking'
    if (invoice.state === 'FAILED') return 'Braintree payment voided or failed · reservation released'
  }
  if (invoice.state === 'AUTHORIZED') return 'Gateway authorized · not yet sent or paid'
  return STATE_LABELS[invoice.state] ?? invoice.state
}

export const BRAINTREE_TEST_CARDS = [
  { id: 'visa', label: 'Test Visa (approved)' },
  { id: 'mastercard', label: 'Test Mastercard (approved)' },
  { id: 'declined', label: 'Test card that is declined' },
]

export function newIdempotencyKey(random = globalThis.crypto) {
  if (random?.randomUUID) return `ui-${random.randomUUID().replace(/-/g, '')}`.slice(0, 64)
  const bytes = new Uint8Array(16)
  random.getRandomValues(bytes)
  return `ui-${Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')}`
}

// The exact JSON body the gateway will receive. Fields like version, hash or
// approval are never part of it: the gateway decides those itself.
export function buildRequest({ milestoneId, amount, currency, payeeId, description, idempotencyKey }) {
  return {
    milestone_id: milestoneId,
    amount: String(amount ?? '').trim(),
    currency: String(currency ?? '').trim().toUpperCase(),
    payee_participant_id: payeeId,
    idempotency_key: idempotencyKey,
    description: (description ?? '').trim(),
  }
}
