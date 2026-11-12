import Header from './components/Header.jsx'
import Footer from './components/Footer.jsx'
import HomePage from './pages/HomePage.jsx'
import WorkspacePage from './pages/WorkspacePage.jsx'
import { useBackendHealth } from './hooks/useBackendHealth.js'
import { useHashRoute } from './hooks/useHashRoute.js'
import { workspaceHref } from './lib/routes.js'
import { sessionsForProject } from './lib/session.js'

export default function App() {
  const health = useBackendHealth()
  const route = useHashRoute()

  let page = <HomePage health={health} />
  if (route.name === 'workspace') {
    page = <WorkspacePage key={`${route.projectId}/${route.participantId}`} projectId={route.projectId} participantId={route.participantId} />
  } else if (route.name === 'project') {
    // Legacy link without an identity: continue as the only stored identity for this project, if there is one.
    const sessions = sessionsForProject(route.projectId)
    if (sessions.length === 1) {
      window.location.replace(workspaceHref(route.projectId, sessions[0].participantId))
    }
  }

  return (
    <div className="app">
      <Header health={health} />
      <main className="main">{page}</main>
      <Footer />
    </div>
  )
}
