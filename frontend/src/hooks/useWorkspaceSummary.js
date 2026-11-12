import { useEffect, useRef, useState } from 'react'
import { getTimeline } from '../api/audit.js'
import { MUTATION_EVENT } from '../api/client.js'
import { getDraft } from '../api/drafts.js'
import { listMessages } from '../api/messages.js'
import { braintreeStatus, getBalances, listDecisions, listInvoices, paypalStatus } from '../api/payments.js'
import { agreementStatus, listVersions, verifyChain } from '../api/versions.js'

// One read-only snapshot of the project's real state, for the workflow stepper and the overview.
// It reloads after every successful change made from this tab, when the tab regains focus,
// and on a slow timer so the other party's actions show up too.
async function load(projectId, signal) {
  const opts = { signal }
  const [messages, draft, status, versions, balances, invoices, decisions, chain, timeline, paypal, braintree] = await Promise.all([
    listMessages(projectId, { limit: 100, signal }),
    getDraft(projectId, opts),
    agreementStatus(projectId, opts),
    listVersions(projectId, opts),
    getBalances(projectId, opts),
    listInvoices(projectId, opts),
    listDecisions(projectId, opts),
    verifyChain(projectId, opts),
    getTimeline(projectId, 0, 200, opts),
    paypalStatus(opts),
    braintreeStatus(opts).catch(() => ({ configured: false, message: 'Braintree status is unavailable.' })),
  ])
  const human = messages.messages.filter((m) => m.role !== 'assistant')
  return {
    messageCount: human.length + (messages.has_more ? 1 : 0),
    draft, status, versions, balances, invoices, decisions, chain, paypal, braintree,
    recent: timeline.events.slice(-7).reverse(),
    eventTotal: timeline.total,
  }
}

export function useWorkspaceSummary(projectId, enabled = true) {
  const [state, setState] = useState({ loading: true, error: null, data: null })
  const [tick, setTick] = useState(0)
  const timer = useRef(null)

  useEffect(() => {
    if (!enabled) return undefined
    const controller = new AbortController()
    load(projectId, controller.signal)
      .then((data) => setState({ loading: false, error: null, data }))
      .catch((error) => {
        if (!controller.signal.aborted) setState((s) => ({ loading: false, error, data: s.data }))
      })
    return () => controller.abort()
  }, [projectId, enabled, tick])

  useEffect(() => {
    if (!enabled) return undefined
    const bump = () => {
      clearTimeout(timer.current)
      timer.current = setTimeout(() => setTick((n) => n + 1), 250)
    }
    const onVisible = () => document.visibilityState === 'visible' && bump()
    window.addEventListener(MUTATION_EVENT, bump)
    window.addEventListener('focus', bump)
    document.addEventListener('visibilitychange', onVisible)
    const interval = setInterval(() => document.visibilityState === 'visible' && bump(), 20000)
    return () => {
      window.removeEventListener(MUTATION_EVENT, bump)
      window.removeEventListener('focus', bump)
      document.removeEventListener('visibilitychange', onVisible)
      clearInterval(interval)
      clearTimeout(timer.current)
    }
  }, [enabled])

  return { ...state, reload: () => setTick((n) => n + 1) }
}
