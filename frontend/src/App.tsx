import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router'
import { useSession } from './session'
import Login from './pages/Login'
import Graph from './pages/Graph'
import Runs from './pages/Runs'
import RunDetail from './pages/RunDetail'
import { Benchmark, Compare } from './pages/Compare'
import { IncotermList, IncotermNew, IncotermPage } from './pages/Incoterms'
import Decision from './pages/Decision'
import Results from './pages/Results'

// Screens not moved to React yet are still the server pages; these links leave the app.
const SERVER_PAGES = [
  ['/datasets', 'Datasets'],
  ['/policies', 'Policies'],
]

export default function App() {
  const { me, loading, signOut } = useSession()
  const location = useLocation()

  if (loading) return <p className="loading">Loading…</p>
  if (!me && location.pathname !== '/login') {
    return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />
  }

  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header>
        <strong>CAP-001 Supply planning</strong>
        {me && (
          <>
            <nav aria-label="Main">
              <NavLink to="/graph">Supply graph</NavLink>
              <NavLink to="/runs">Solve runs</NavLink>
              <NavLink to="/compare">Compare</NavLink>
              <NavLink to="/decision">Decision summary</NavLink>
              <NavLink to="/incoterms">Incoterms</NavLink>
              {SERVER_PAGES.map(([href, label]) => <a key={href} href={href}>{label}</a>)}
            </nav>
            <span className="who">
              Signed in as <strong>{me.actor}</strong> · roles: {me.roles.join(', ') || 'none'}
            </span>
            <button className="secondary" type="button" onClick={() => signOut()}>Sign out</button>
          </>
        )}
      </header>
      <main id="main">
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/graph" element={<Graph />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/runs/:runId" element={<RunDetail />} />
          <Route path="/runs/:runId/results" element={<Results />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/compare/benchmark" element={<Benchmark />} />
          <Route path="/decision" element={<Decision />} />
          <Route path="/incoterms" element={<IncotermList />} />
          <Route path="/incoterms/new" element={<IncotermNew />} />
          <Route path="/incoterms/:lineage/:code" element={<IncotermPage />} />
          <Route path="*" element={<Navigate to="/graph" replace />} />
        </Routes>
      </main>
    </>
  )
}
