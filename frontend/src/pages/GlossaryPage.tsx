import { ExportTable } from '../components'
import { useGlossary } from '../glossary'

// Every measure the application shows, in plain words, and the method's terms.
export default function GlossaryPage() {
  const { glossary } = useGlossary()
  if (!glossary) return <p className="loading">Loading…</p>
  const seen = new Set<string>()
  const rows = Object.values(glossary.metrics).filter((m) => !seen.has(m.label) && seen.add(m.label))
    .sort((a, b) => a.label.localeCompare(b.label))
  return (
    <>
      <h1>Glossary</h1>
      <p>What every measure in the application means. Amounts are in euros (EUR); quantities in units of the material.</p>
      <h2>Terms</h2>
      <dl className="glossary">{glossary.terms.map((t) => <div key={t.term}><dt>{t.term}</dt><dd>{t.explain}</dd></div>)}</dl>
      <h2>Measures</h2>
      <ExportTable filename="glossary">
        <table>
          <thead><tr><th scope="col">Measure</th><th scope="col">What it means</th><th scope="col">Better when</th></tr></thead>
          <tbody>{rows.map((m) => (
            <tr key={m.label}><th scope="row">{m.label}</th><td>{m.explain}</td><td>{m.better ?? '—'}</td></tr>
          ))}</tbody>
        </table>
      </ExportTable>
    </>
  )
}
