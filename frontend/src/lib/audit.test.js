import assert from 'node:assert/strict'
import { test } from 'node:test'
import { exportPath, isLocalTarget, isLocalTestServer, providerLinkLabel, ruleLabel, statusSourceLabel, versionBadges } from './audit.js'

test('latest frozen and authoritative versions are labelled differently', () => {
  assert.deepEqual(versionBadges({ is_latest_frozen: true, is_latest_fully_approved: false }).map((b) => b.key), ['latest'])
  assert.match(versionBadges({ is_latest_frozen: true, is_latest_fully_approved: false })[0].text, /not yet agreed/)
  assert.deepEqual(versionBadges({ is_latest_frozen: false, is_latest_fully_approved: true }).map((b) => b.key), ['authoritative'])
  assert.deepEqual(versionBadges({ is_latest_frozen: true, is_latest_fully_approved: true }).map((b) => b.key), ['authoritative', 'latest'])
  assert.deepEqual(versionBadges({ is_latest_frozen: false, is_latest_fully_approved: false }), [])
})

test('PayPal status source is explicit', () => {
  assert.match(statusSourceLabel({ status_source: 'local' }), /Local ProofPay status/)
  assert.match(statusSourceLabel({ status_source: 'paypal', last_synced_at: 'x' }), /Read from PayPal/)
  assert.equal(statusSourceLabel(null), 'No invoice')
})

test('gateway rules have readable labels with a safe fallback', () => {
  assert.equal(ruleLabel('milestone_amount'), 'Within the approved milestone amount')
  assert.equal(ruleLabel('some_new_rule'), 'some new rule')
})

test('export paths match the backend contract', () => {
  assert.equal(exportPath('p1', 'json'), '/api/projects/p1/audit/export?format=json')
  assert.equal(exportPath('p1', 'csv', 'invoices'), '/api/projects/p1/audit/export?format=csv&table=invoices')
})

test('local test server data is never labelled as PayPal', () => {
  assert.equal(isLocalTestServer({ target: 'local_test_server' }), true)
  assert.equal(isLocalTestServer({ target: 'sandbox' }), false)
  assert.equal(isLocalTarget('LOCAL TEST SERVER 127.0.0.1:11600 (not PayPal)'), true)
  assert.equal(isLocalTarget('PayPal Sandbox API'), false)
  assert.match(providerLinkLabel(true), /not PayPal/)
  assert.equal(providerLinkLabel(false), 'Open in PayPal Sandbox')
  assert.match(statusSourceLabel({ status_source: 'paypal', api_target: 'LOCAL TEST SERVER 127.0.0.1:1 (not PayPal)' }), /not PayPal/)
})
