import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildRequest, invoiceActions, newIdempotencyKey, STATE_LABELS } from './payments.js'

test('authorized is never shown as paid or sent', () => {
  assert.match(STATE_LABELS.AUTHORIZED, /not yet at PayPal/)
  assert.doesNotMatch(STATE_LABELS.AUTHORIZED, /paid|sent/i)
  assert.match(STATE_LABELS.CREATED, /not sent/)
  assert.match(STATE_LABELS.PAID, /PayPal Sandbox/)
})

test('only the freelancer gets create/send/cancel actions', () => {
  assert.equal(invoiceActions('AUTHORIZED', 'client').submit, false)
  assert.equal(invoiceActions('AUTHORIZED', 'client').cancel, false)
  assert.equal(invoiceActions('AUTHORIZED', 'freelancer').submit, true)
  assert.equal(invoiceActions('PAID', 'freelancer').cancel, false)
  assert.equal(invoiceActions('CANCELLED', 'freelancer').submit, false)
  assert.equal(invoiceActions('UNKNOWN', 'freelancer').submitLabel, 'Reconcile & finish')
})

test('requests contain only request fields, amounts as strings', () => {
  const body = buildRequest({ milestoneId: 'm', amount: ' 250.00 ', currency: 'usd', payeeId: 'c', description: ' x ', idempotencyKey: 'k' })
  assert.deepEqual(body, { milestone_id: 'm', amount: '250.00', currency: 'USD', payee_participant_id: 'c', idempotency_key: 'k', description: 'x' })
  assert.equal(typeof body.amount, 'string')
  for (const forbidden of ['decision', 'version_no', 'content_hash', 'approved']) assert.equal(forbidden in body, false)
})

test('idempotency keys are unique and valid for the backend', () => {
  const a = newIdempotencyKey()
  const b = newIdempotencyKey()
  assert.notEqual(a, b)
  assert.match(a, /^[A-Za-z0-9_-]{8,64}$/)
})

test('Braintree actions follow the role, state and provider', async () => {
  const { invoiceActions, stateLabel } = await import('./payments.js')
  assert.equal(invoiceActions('AUTHORIZED', 'client').braintreePay, true)
  assert.equal(invoiceActions('AUTHORIZED', 'freelancer').braintreePay, false)
  assert.equal(invoiceActions('SENT', 'client', 'paypal').braintreePay, false)
  const paid = invoiceActions('PAID', 'freelancer', 'braintree')
  assert.deepEqual([paid.submit, paid.refresh, paid.cancel, paid.braintreeRefresh], [false, false, false, true])
  assert.equal(invoiceActions('UNKNOWN', 'freelancer', 'braintree').submit, false)
  assert.match(stateLabel({ state: 'PAID', payment_provider: 'braintree', braintree_status: 'submitted_for_settlement' }), /Braintree Sandbox · submitted for settlement/)
  assert.match(stateLabel({ state: 'PAID', payment_provider: 'paypal' }), /PayPal/)
  assert.doesNotMatch(stateLabel({ state: 'AUTHORIZED' }), /paid in/i)
})
