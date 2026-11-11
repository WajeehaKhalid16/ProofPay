import { useCallback, useEffect, useState } from 'react'

// Load data once per `deps` change, with loading / error / reload handling.
export function useAsync(load, deps) {
  const [state, setState] = useState({ loading: true, error: null, data: undefined })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setState((s) => ({ ...s, loading: true, error: null }))
    load(controller.signal)
      .then((data) => setState({ loading: false, error: null, data }))
      .catch((err) => {
        if (!controller.signal.aborted) setState({ loading: false, error: err, data: undefined })
      })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, attempt])

  const reload = useCallback(() => setAttempt((n) => n + 1), [])
  const setData = useCallback((data) => setState({ loading: false, error: null, data }), [])

  return { ...state, reload, setData }
}
