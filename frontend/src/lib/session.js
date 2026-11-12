// Demo sessions remembered on this device.
//
// A session is a bearer token issued by the backend in exchange for a
// participant's access key. The token alone identifies the participant to the
// server; the role and name stored here are only for display. The backend
// never trusts them.
//
// Several sessions can be stored (for example the freelancer in one tab and
// the client in another). Each workspace URL names the participant it acts as.

const KEY = 'proofpay.sessions.v1'

function defaultStorage() {
  try {
    return globalThis.localStorage ?? null
  } catch {
    return null
  }
}

function read(storage) {
  if (!storage) return {}
  try {
    const parsed = JSON.parse(storage.getItem(KEY) || '{}')
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {}
  } catch {
    return {}
  }
}

function write(storage, sessions) {
  if (!storage) return
  try {
    storage.setItem(KEY, JSON.stringify(sessions))
  } catch {
    // Storage full or blocked: sessions simply are not remembered.
  }
}

// Build a stored session from the backend's sign-in response.
export function fromSignIn(response) {
  return {
    token: response.token,
    participantId: response.participant.id,
    role: response.participant.role,
    displayName: response.participant.display_name,
    projectId: response.project_id,
    projectTitle: response.project_title,
    expiresAt: response.expires_at ?? null,
  }
}

export function isExpired(session, now = new Date()) {
  return Boolean(session.expiresAt) && new Date(session.expiresAt) <= now
}

export function listSessions(storage = defaultStorage(), now = new Date()) {
  return Object.values(read(storage))
    .filter((s) => s && s.token && s.participantId && !isExpired(s, now))
    .sort((a, b) => (a.projectTitle || '').localeCompare(b.projectTitle || '') || a.role.localeCompare(b.role))
}

export function getSession(participantId, storage = defaultStorage(), now = new Date()) {
  const s = read(storage)[participantId]
  return s && !isExpired(s, now) ? s : null
}

export function sessionsForProject(projectId, storage = defaultStorage(), now = new Date()) {
  return listSessions(storage, now).filter((s) => s.projectId === projectId)
}

export function saveSession(session, storage = defaultStorage()) {
  const all = read(storage)
  all[session.participantId] = session
  write(storage, all)
}

export function removeSession(participantId, storage = defaultStorage()) {
  const all = read(storage)
  delete all[participantId]
  write(storage, all)
}
