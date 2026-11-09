import Header from './components/Header.jsx'
import Footer from './components/Footer.jsx'
import HomePage from './pages/HomePage.jsx'
import { useBackendHealth } from './hooks/useBackendHealth.js'

export default function App() {
  const health = useBackendHealth()

  return (
    <div className="app">
      <Header health={health} />
      <main className="main">
        <HomePage health={health} />
      </main>
      <Footer />
    </div>
  )
}
