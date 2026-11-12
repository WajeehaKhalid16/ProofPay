// Run with: npm test
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { parseRoute, workspaceHref } from './routes.js'
import { fromSignIn, getSession, listSessions, removeSession, saveSession, sessionsForProject } from './session.js'
import { diffTerms, EVIDENCE_LABELS, shortHash } from './versionDiff.js'

function memoryStorage() {
  const data = new Map()
  return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, String(v)) }
}

const signIn = (role, pid = 'p1', expires = '2999-01-01T00:00:00Z') => ({
  token: `tok-${role}`,
  expires_at: expires,
  project_id: pid,
  project_title: 'Site',
  participant: { id: `${pid}-${role}`, role, display_name: role === 'client' ? 'Cal' : 'Fay' },
})

test('routes name the acting participant', () => {
  assert.deepEqual(parseRoute('#/projects/abc/as/u1'), { name: 'workspace', projectId: 'abc', participantId: 'u1' })
  assert.deepEqual(parseRoute('#/projects/abc'), { name: 'project', projectId: 'abc' })
  assert.deepEqual(parseRoute('#/projects/abc/as/../x'), { name: 'home' })
  assert.equal(workspaceHref('abc', 'u1'), '#/projects/abc/as/u1')
})

test('sessions are stored per participant, so two identities can coexist', () => {
  const storage = memoryStorage()
  saveSession(fromSignIn(signIn('freelancer')), storage)
  saveSession(fromSignIn(signIn('client')), storage)
  assert.equal(listSessions(storage).length, 2)
  assert.equal(getSession('p1-client', storage).token, 'tok-client')
  assert.equal(sessionsForProject('p1', storage).length, 2)
  removeSession('p1-client', storage)
  assert.equal(getSession('p1-client', storage), null)
})

test('expired sessions are ignored', () => {
  const storage = memoryStorage()
  saveSession(fromSignIn(signIn('client', 'p2', '2000-01-01T00:00:00Z')), storage)
  assert.equal(listSessions(storage).length, 0)
  assert.equal(getSession('p2-client', storage), null)
})

test('corrupt storage does not crash', () => {
  const storage = memoryStorage()
  storage.setItem('proofpay.sessions.v1', '{not json')
  assert.deepEqual(listSessions(storage), [])
})

test('version diff reports changed terms and milestones', () => {
  const before = { title: 'Site', total_amount: '500.00', currency: 'USD', deliverables: ['Pages'], milestones: [{ name: 'A', amount: '250.00' }, { name: 'B', amount: '250.00' }] }
  const after = { title: 'Site', total_amount: '650.00', currency: 'USD', deliverables: ['Pages', 'Blog'], milestones: [{ name: 'A', amount: '300.00' }] }
  const changes = diffTerms(before, after)
  assert.deepEqual(changes.map((c) => c.field), ['Total', 'Deliverables', 'Milestone 1 amount', 'Milestone 2'])
  assert.equal(changes[0].before, '500.00')
  assert.equal(changes[0].after, '650.00')
  assert.deepEqual(diffTerms(before, before), [])
})

test('evidence labels separate trusted records from conversation and memory', () => {
  assert.equal(EVIDENCE_LABELS.approval, 'Approval record')
  assert.equal(EVIDENCE_LABELS.draft, 'Draft (not approved)')
  assert.equal(EVIDENCE_LABELS.memory, 'AI-extracted memory')
  assert.equal(shortHash('a'.repeat(64)), 'aaaaaaaaaa…aaaaaa')
})
