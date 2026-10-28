import { useState, type FormEvent } from 'react'
import { Navigate, useSearchParams } from 'react-router'
import { useSession } from '../session'

export default function Login() {
  const { me, signIn } = useSession()
  const [params] = useSearchParams()
  const [actorId, setActorId] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const next = params.get('next')?.startsWith('/') ? params.get('next')! : '/graph'

  if (me) return <Navigate to={next} replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await signIn(actorId.trim(), password)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="login" onSubmit={submit}>
      <h1>Sign in</h1>
      <div aria-live="polite">{error && <p className="banner error" role="alert">{error}</p>}</div>
      <label htmlFor="actor">User name</label>
      <input id="actor" value={actorId} onChange={(e) => setActorId(e.target.value)} autoComplete="username" required />
      <label htmlFor="password">Password</label>
      <input id="password" type="password" value={password} onChange={(e) => setPassword(e.target.value)}
             autoComplete="current-password" required />
      <p><button type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button></p>
    </form>
  )
}
