import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router'
import nav from './nav.json'
import { useSession } from './session'
import Login from './pages/Login'
import Graph from './pages/Graph'
import Runs from './pages/Runs'
import RunDetail from './pages/RunDetail'
import { Benchmark, Compare } from './pages/Compare'
import { IncotermList, IncotermNew, IncotermPage } from './pages/Incoterms'
import Decision from './pages/Decision'
import Results from './pages/Results'
import GlossaryPage from './pages/GlossaryPage'
import { DatasetList, DatasetPage, MasterPage, RecordNew, RecordPage } from './pages/Datasets'
import Policies from './pages/Policies'

// One main menu for every page (frontend/src/nav.json, also read by the server pages).
// Screens not moved to React yet are server pages: plain links that leave the app.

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
        <a className="brand" href="/"><strong>CAP-001 Supply planning</strong></a>
        {me && (
          <>
            <nav aria-label="Main">
              {nav.items.map((item) => 'server' in item && item.server
                ? <a key={item.href} href={item.href}>{item.label}</a>
                : <NavLink key={item.href} to={item.href}>{item.label}</NavLink>)}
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
          <Route path="/glossary" element={<GlossaryPage />} />
          <Route path="/datasets" element={<DatasetList />} />
          <Route path="/datasets/:lineage" element={<DatasetPage />} />
          <Route path="/datasets/:lineage/:master" element={<MasterPage />} />
          <Route path="/datasets/:lineage/:master/record" element={<RecordPage />} />
          <Route path="/datasets/:lineage/:master/new" element={<RecordNew />} />
          <Route path="/policies" element={<Policies />} />
          <Route path="/incoterms" element={<IncotermList />} />
          <Route path="/incoterms/new" element={<IncotermNew />} />
          <Route path="/incoterms/:lineage/:code" element={<IncotermPage />} />
          <Route path="*" element={<Navigate to="/graph" replace />} />
        </Routes>
      </main>
    </>
  )
}
