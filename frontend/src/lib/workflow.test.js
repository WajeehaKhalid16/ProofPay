import assert from 'node:assert/strict'
import { test } from 'node:test'
import { billedShare, computeWorkflow } from './workflow.js'

const v = (n, status, roles) => ({ version_no: n, status, approved_roles: roles })
const states = (w) => Object.fromEntries(w.stages.map((s) => [s.id, s.state]))

test('an empty project starts at Discuss and blocks later steps with reasons', () => {
  const w = computeWorkflow({}, 'freelancer')
  assert.equal(w.currentId, 'discuss')
  assert.equal(states(w).discuss, 'current')
  assert.equal(states(w).freeze, 'blocked')
  assert.match(w.stages.find((s) => s.id === 'authorize').blockedBy, /approved by both/)
  assert.equal(states(w).verify, 'upcoming')
})

test('an incomplete draft keeps Draft current and names the open checks', () => {
  const w = computeWorkflow({ messageCount: 2, draft: { validation: { is_complete: false, issues: [1, 2] } } }, 'client')
  assert.equal(w.currentId, 'draft')
  assert.match(w.stages[1].summary, /2 checks still to fix/)
})

test('a partially approved version waits on the missing party only', () => {
  const summary = { messageCount: 1, draft: { validation: { is_complete: true, issues: [] } },
    status: { latest_approved_version_no: null }, versions: [v(1, 'partially_approved', ['freelancer'])], chain: { status: 'verified', versions_checked: 1 } }
  const asClient = computeWorkflow(summary, 'client')
  assert.equal(asClient.currentId, 'approve')
  assert.equal(asClient.next.yourTurn, true)
  assert.match(asClient.next.action, /approve version 1/)
  const asFreelancer = computeWorkflow(summary, 'freelancer')
  assert.equal(asFreelancer.next.yourTurn, false)
  assert.match(asFreelancer.stages[3].summary, /waiting for the client/)
})

test('an approved version makes Authorize current; a BLOCK alone does not complete it', () => {
  const base = { messageCount: 1, draft: { validation: { is_complete: true, issues: [] } }, status: { latest_approved_version_no: 1 },
    versions: [v(1, 'fully_approved', ['freelancer', 'client'])], balances: { has_approved_version: true, recipient_email: 'c@example.com' } }
  const blocked = computeWorkflow({ ...base, decisions: [{ decision: 'BLOCK', reason_code: 'MILESTONE_AMOUNT_EXCEEDED', explanation: 'x' }] }, 'freelancer')
  assert.equal(blocked.currentId, 'authorize')
  assert.equal(blocked.stages[4].lastDecision.decision, 'BLOCK')
  assert.match(blocked.stages[5].blockedBy, /can never be paid/)
  const allowed = computeWorkflow({ ...base, decisions: [{ decision: 'ALLOW', reason_code: 'AUTHORIZED' }], invoices: [{ state: 'AUTHORIZED' }] }, 'client')
  assert.equal(allowed.currentId, 'pay')
  assert.equal(allowed.next.yourTurn, true)
  const paid = computeWorkflow({ ...base, decisions: [{ decision: 'ALLOW' }], invoices: [{ state: 'PAID' }], chain: { status: 'verified', versions_checked: 1 } }, 'client')
  assert.deepEqual([states(paid).pay, states(paid).verify], ['done', 'done'])
})

test('a newer unapproved version is flagged while the approved one still governs', () => {
  const w = computeWorkflow({ messageCount: 1, draft: { validation: { is_complete: true, issues: [] } },
    status: { latest_approved_version_no: 1, draft_differs_from_latest_version: false },
    versions: [v(1, 'fully_approved', ['freelancer', 'client']), v(2, 'awaiting_approvals', [])] }, 'client')
  const approve = w.stages[3]
  assert.equal(approve.state, 'done')
  assert.equal(approve.attention, true)
  assert.match(approve.todo, /version 1 still sets the payment limits/)
  assert.equal(w.authoritativeVersion, 1)
  assert.equal(w.latestVersion, 2)
})

test('an invalid hash chain raises an alert; a missing client email blocks authorization', () => {
  const w = computeWorkflow({ versions: [v(1, 'fully_approved', ['freelancer', 'client'])], status: { latest_approved_version_no: 1 },
    balances: { has_approved_version: true, recipient_email: null }, chain: { status: 'invalid', versions_checked: 1 } }, 'freelancer')
  assert.equal(states(w).verify, 'alert')
  assert.match(w.stages[4].blockedBy, /invoice email/)
})

test('billed share is clamped and safe for missing data', () => {
  assert.equal(billedShare({ approved_total: '500.00', reserved_or_billed: '200.00' }), 0.4)
  assert.equal(billedShare({ approved_total: '0', reserved_or_billed: '5' }), 0)
  assert.equal(billedShare(null), 0)
})
