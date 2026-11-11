import Header from './components/Header.jsx'
import Footer from './components/Footer.jsx'
import HomePage from './pages/HomePage.jsx'
import WorkspacePage from './pages/WorkspacePage.jsx'
import { useBackendHealth } from './hooks/useBackendHealth.js'
import { useHashRoute } from './hooks/useHashRoute.js'

export default function App() {
  const health = useBackendHealth()
  const route = useHashRoute()

  return (
    <div className="app">
      <Header health={health} />
      <main className="main">
        {route.name === 'project' ? <WorkspacePage key={route.id} projectId={route.id} /> : <HomePage health={health} />}
      </main>
      <Footer />
    </div>
  )
}
