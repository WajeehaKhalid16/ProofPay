// Derives the agreement-to-payment workflow from what the backend reports.
// Pure functions: nothing here decides anything; it only describes server state.
//
// Stage states:
//   done     the backend shows this step has happened
//   current  the next step someone can take now
//   blocked  cannot proceed until an earlier step is finished (reason given)
//   upcoming not reached yet
//   alert    needs attention (for example, an invalid hash chain)

export const STAGES = ['discuss', 'draft', 'freeze', 'approve', 'authorize', 'pay', 'verify']

export const STAGE_LABELS = {
  discuss: 'Discuss',
  draft: 'Draft',
  freeze: 'Freeze',
  approve: 'Approve',
  authorize: 'Authorize',
  pay: 'Pay',
  verify: 'Verify',
}

const ACTOR_LABELS = { freelancer: 'Freelancer', client: 'Client', both: 'Both parties', either: 'Either party', system: 'ProofPay' }
export const actorLabel = (actor) => ACTOR_LABELS[actor] ?? ''

const PAID_STATES = ['PAID']
const OPEN_STATES = ['AUTHORIZED', 'CREATING', 'CREATED', 'SENDING', 'SENT', 'UNKNOWN']

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

export function computeWorkflow(summary, role) {
  const { messageCount = 0, draft = null, status = null, versions = [], balances = null, invoices = [], decisions = [], chain = null } = summary ?? {}
  const latest = versions.length ? versions[versions.length - 1] : null
  const approvedNo = status?.latest_approved_version_no ?? null
  const hasVersion = Boolean(latest)
  const latestApproved = Boolean(latest && latest.status === 'fully_approved')
  const issues = draft?.validation?.issues?.length ?? 0
  const draftComplete = Boolean(draft?.validation?.is_complete)
  const draftDiffers = Boolean(status?.draft_differs_from_latest_version)
  const allows = decisions.filter((d) => d.decision === 'ALLOW')
  const blocks = decisions.filter((d) => d.decision === 'BLOCK')
  const lastDecision = decisions[0] ?? null // newest first
  const paid = invoices.filter((i) => PAID_STATES.includes(i.state))
  const open = invoices.filter((i) => OPEN_STATES.includes(i.state))
  const uncertain = invoices.filter((i) => i.state === 'UNKNOWN')
  const missing = latest ? ['freelancer', 'client'].filter((r) => !latest.approved_roles.includes(r)) : []

  const stages = []
  const add = (id, done, fields) => stages.push({ id, label: STAGE_LABELS[id], done, ...fields })

  add('discuss', messageCount > 0 || Boolean(draft) || hasVersion, {
    actor: 'both',
    tab: 'conversation',
    summary: messageCount > 0 ? `${plural(messageCount, 'message')} in the conversation` : 'No messages yet',
    todo: 'Talk through the scope, milestones and price. Messages are context only: nothing said here is agreed until both of you approve a frozen version.',
    action: 'Open conversation',
  })

  add('draft', hasVersion || draftComplete, {
    actor: 'either',
    attention: hasVersion && draftDiffers,
    tab: 'agreement',
    summary: !draft
      ? 'No draft yet'
      : issues > 0
        ? `Draft saved · ${plural(issues, 'check')} still to fix`
        : hasVersion && draftDiffers
          ? `Draft has changes that are not in version ${latest.version_no}`
          : 'Draft is complete',
    todo: !draft
      ? 'Write the terms: scope, deliverables, currency, total and milestones. The AI can propose them from the conversation for you to review.'
      : issues > 0
        ? 'Fix every check listed under the draft, then save.'
        : 'The draft is ready to be frozen.',
    action: draft ? 'Open draft' : 'Start the draft',
  })

  add('freeze', hasVersion, {
    actor: 'either',
    tab: 'agreement',
    summary: hasVersion ? `Version ${latest.version_no} frozen` : 'Nothing frozen yet',
    blockedBy: !draft ? 'There is no draft to freeze.' : !draftComplete ? 'The draft still has checks to fix.' : null,
    todo: 'Freezing turns the saved draft into a numbered version that can never be edited. Its fingerprint (hash) is what each of you approves.',
    action: 'Freeze the draft',
  })

  // Done once some version is approved by both; a newer version still waiting is flagged, not hidden.
  add('approve', latestApproved || Boolean(approvedNo), {
    attention: hasVersion && !latestApproved,
    actor: missing.length === 2 ? 'both' : missing[0] ?? 'both',
    tab: 'agreement',
    summary: !hasVersion
      ? 'No version to approve'
      : latestApproved
        ? `Version ${latest.version_no} approved by both parties`
        : missing.length === 2
          ? `Version ${latest.version_no} is waiting for both approvals`
          : `Version ${latest.version_no} is waiting for the ${missing[0]}`,
    blockedBy: !hasVersion ? 'Freeze a version first.' : null,
    todo: latestApproved
      ? 'Both parties approved this exact version.'
      : hasVersion && approvedNo
        ? `Until both approve version ${latest.version_no}, version ${approvedNo} still sets the payment limits.`
        : 'Each party approves separately, signed in as themselves. Approval names the exact hash you were shown.',
    waitingOn: missing,
    action: missing.includes(role) ? `Review and approve version ${latest?.version_no}` : 'View approvals',
  })

  const hasAuthority = Boolean(approvedNo)
  const emailMissing = hasAuthority && balances?.has_approved_version && !balances.recipient_email
  add('authorize', allows.length > 0, {
    actor: 'freelancer',
    tab: 'payments',
    summary: allows.length
      ? `${plural(allows.length, 'request')} allowed${blocks.length ? ` · ${blocks.length} blocked` : ''}`
      : blocks.length
        ? `${plural(blocks.length, 'request')} blocked · none allowed yet`
        : 'No invoice request yet',
    blockedBy: !hasAuthority
      ? 'No version is approved by both parties, so nothing can be authorized.'
      : emailMissing
        ? 'The approved version has no client invoice email. The client sets it, then a new version must be approved.'
        : null,
    todo: 'The freelancer requests an invoice for a milestone. The Authorization Gateway checks it against the approved version and answers ALLOW or BLOCK. No AI takes part in that decision.',
    lastDecision: lastDecision ? { decision: lastDecision.decision, reason: lastDecision.reason_code, explanation: lastDecision.explanation } : null,
    action: role === 'freelancer' ? 'Request an invoice' : 'View decisions',
  })

  add('pay', paid.length > 0 && open.length === 0, {
    actor: 'client',
    tab: 'payments',
    summary: paid.length || open.length
      ? [paid.length ? `${paid.length} paid` : null, open.length ? `${open.length} awaiting payment` : null, uncertain.length ? `${uncertain.length} uncertain` : null].filter(Boolean).join(' · ')
      : 'Nothing to pay yet',
    blockedBy: allows.length === 0 ? 'A payment needs an ALLOW decision first. A blocked request can never be paid.' : null,
    todo: 'The client pays an authorized invoice in the Braintree Sandbox, or the freelancer sends it as a PayPal Sandbox invoice. Either way it is an explicit human action for exactly the authorized amount.',
    action: role === 'client' ? 'Pay an authorized invoice' : 'View invoices',
  })

  add('verify', chain?.status === 'verified', {
    actor: 'either',
    tab: 'audit',
    summary: !chain || chain.status === 'empty'
      ? 'Nothing to verify yet'
      : chain.status === 'verified'
        ? `Hash chain verified · ${plural(chain.versions_checked, 'version')}`
        : 'Hash chain is INVALID',
    alert: chain?.status === 'invalid',
    todo: 'The audit trail links every version, approval, decision and payment. The hash chain is recomputed by the backend each time you look.',
    action: 'Open audit trail',
  })

  // First unfinished step among the first six is the current one; later ones wait for it.
  let currentId = null
  for (const s of stages) {
    if (s.id === 'verify') {
      s.state = s.alert ? 'alert' : s.done ? 'done' : hasVersion ? 'current' : 'upcoming'
      continue
    }
    if (s.done) s.state = 'done'
    else if (!currentId) {
      currentId = s.id
      s.state = s.blockedBy ? 'blocked' : 'current'
    } else s.state = s.blockedBy ? 'blocked' : 'upcoming'
  }
  // New terms being negotiated after an approved version: surface it without hiding the payment steps.
  const renegotiating = hasVersion && (draftDiffers || !latestApproved) && Boolean(approvedNo)

  const current = stages.find((s) => s.id === currentId) ?? stages[stages.length - 1]
  const yourTurn = current.actor === role || current.actor === 'both' || current.actor === 'either' || (current.waitingOn ?? []).includes(role)
  return {
    stages,
    currentId: current.id,
    next: {
      stage: current.id,
      label: current.label,
      text: current.blockedBy ?? current.todo,
      action: current.action,
      tab: current.tab,
      actor: current.actor,
      yourTurn: Boolean(yourTurn) && !current.blockedBy,
    },
    renegotiating,
    authoritativeVersion: approvedNo,
    latestVersion: latest?.version_no ?? null,
  }
}

// Display-only share of the approved total that is reserved or billed (for a progress bar).
// The amounts themselves are always shown as the backend's exact strings.
export function billedShare(balances) {
  const total = Number(balances?.approved_total)
  const used = Number(balances?.reserved_or_billed)
  if (!Number.isFinite(total) || !Number.isFinite(used) || total <= 0) return 0
  return Math.max(0, Math.min(1, used / total))
}
