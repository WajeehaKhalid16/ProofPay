// Hash routes:
//   #/                                    home
//   #/projects/<projectId>/as/<participantId>   workspace acting as one participant
//   #/projects/<projectId>                 legacy link (resolved to a stored session)

const ID = '[A-Za-z0-9_-]+'
const WORKSPACE_RE = new RegExp(`^#/projects/(${ID})/as/(${ID})/?$`)
const LEGACY_RE = new RegExp(`^#/projects/(${ID})/?$`)

export function parseRoute(hash) {
  let match = hash.match(WORKSPACE_RE)
  if (match) return { name: 'workspace', projectId: match[1], participantId: match[2] }
  match = hash.match(LEGACY_RE)
  if (match) return { name: 'project', projectId: match[1] }
  return { name: 'home' }
}

export const workspaceHref = (projectId, participantId) => `#/projects/${projectId}/as/${participantId}`
