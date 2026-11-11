import { useEffect, useState } from 'react'

// Tiny hash router: "#/" is home, "#/projects/<id>" is a workspace.
// Hash routing keeps the Vite dev server and any static host simple.
function parse(hash) {
  const match = hash.match(/^#\/projects\/([A-Za-z0-9_-]+)\/?$/)
  return match ? { name: 'project', id: match[1] } : { name: 'home' }
}

export function useHashRoute() {
  const [route, setRoute] = useState(() => parse(window.location.hash))

  useEffect(() => {
    const onChange = () => {
      setRoute(parse(window.location.hash))
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])

  return route
}

export const projectHref = (id) => `#/projects/${id}`
