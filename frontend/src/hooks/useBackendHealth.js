import { useCallback, useEffect, useState } from 'react'
import { getHealth } from '../api/health.js'

// status: 'checking' | 'connected' | 'unavailable'
export function useBackendHealth() {
  const [state, setState] = useState({ status: 'checking', error: null, checkedAt: null })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setState((prev) => ({ ...prev, status: 'checking', error: null }))

    getHealth({ signal: controller.signal })
      .then(() => setState({ status: 'connected', error: null, checkedAt: new Date() }))
      .catch((err) => {
        if (controller.signal.aborted) return
        setState({ status: 'unavailable', error: err.message, checkedAt: new Date() })
      })

    return () => controller.abort()
  }, [attempt])

  const retry = useCallback(() => setAttempt((n) => n + 1), [])

  return { ...state, retry }
}
