// Run with: npm test  (Node's built-in test runner; no extra dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  applyProposal,
  emptyForm,
  fromDraft,
  hasUnsavedChanges,
  needsConfirmBeforeProposal,
  toBody,
} from './draftForm.js'

const proposal = {
  title: 'AI title',
  scope: 'AI scope',
  deliverables: ['Five pages'],
  currency: 'USD',
  total_amount: '500.00',
  revision_allowance: 2,
  additional_terms: null,
  milestones: [{ name: 'Design', description: null, amount: '250.00', currency: 'USD' }],
}

const savedDraft = {
  title: 'Saved title',
  scope: 'Saved scope',
  deliverables: ['One'],
  currency: 'USD',
  total_amount: '100.00',
  revision_allowance: null,
  additional_terms: '',
  milestones: [{ id: 'm1', name: 'Only', description: '', amount: '100.00' }],
  provenance: {
    title: { source: 'ai_proposed', proposal_id: 'p1' },
    'milestones.m1.amount': { source: 'ai_reviewed', proposal_id: 'p1' },
  },
}

test('a fresh blank form needs no confirmation', () => {
  assert.equal(needsConfirmBeforeProposal(emptyForm(), null), false)
})

test('unsaved typing in a never-saved draft requires confirmation (F-12)', () => {
  const form = { ...emptyForm(), title: 'My own words' }
  assert.equal(hasUnsavedChanges(form, null), true)
  assert.equal(needsConfirmBeforeProposal(form, null), true)
})

test('an unedited saved draft needs no confirmation; an edited one does', () => {
  const form = fromDraft(savedDraft)
  assert.equal(needsConfirmBeforeProposal(form, savedDraft), false)
  assert.equal(needsConfirmBeforeProposal({ ...form, scope: 'Changed' }, savedDraft), true)
})

test('loading a proposal does not save and keeps unproposed values', () => {
  const form = { ...emptyForm(), additional_terms: 'Kept by the person' }
  const next = applyProposal(form, proposal, 'p9')
  assert.equal(next.title, 'AI title')
  assert.equal(next.additional_terms, 'Kept by the person')
  assert.equal(next.ai.title, 'ai_proposed')
  assert.equal(next.ai.additional_terms, undefined)
  assert.equal(next.sourceProposalId, 'p9')
  // The original object is untouched (no hidden mutation of saved state).
  assert.equal(form.title, '')
})

test('toBody sends the proposal id but never provenance labels or origin', () => {
  const body = toBody(applyProposal(emptyForm(), proposal, 'p9'))
  assert.equal(body.source_proposal_id, 'p9')
  assert.equal('origin' in body, false)
  assert.equal('ai' in body, false)
  assert.equal('provenance' in body, false)
})

test('provenance from the server becomes display flags', () => {
  const form = fromDraft(savedDraft)
  assert.equal(form.ai.title, 'ai_proposed')
  assert.equal(form.milestones[0].ai, 'ai_reviewed')
  assert.equal(form.ai.scope, undefined)
})

test('amounts and revision counts are passed as typed, never converted to floats', () => {
  const form = { ...emptyForm(), total_amount: ' 0.30 ', revision_allowance: '2' }
  assert.equal(toBody(form).total_amount, '0.30')
  assert.equal(toBody(form).revision_allowance, 2)
  assert.equal(toBody({ ...form, revision_allowance: '2.5' }).revision_allowance, '2.5')
})
