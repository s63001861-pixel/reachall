import { FormEvent, useEffect, useState } from 'react'
import { api, ApiError, useApi, useLive } from './api'
import { Batches } from './Batches'
import { Connections } from './Connections'
import { Reviews } from './Reviews'
import { Report } from './Report'
import { Wall } from './Wall'

export type RecallRow = { id: number; batch: string; product: string; hazard: string; severity: string; status: string }
export type Overview = { radar: RadarRow[]; recalls: RecallRow[]; reviews: number; failed_jobs: number }
export type RadarRow = { batch: string; product: string; sold: number; complaints: number; danger: number; expected: number; p: number; level: 'alarm' | 'watch' | 'ok'; recall_id: number | null }

const TABS = [['batches', 'Batches'], ['wall', 'Live wall'], ['reviews', 'Photo checks'], ['report', 'Proof report'], ['connections', 'Connections']] as const
type Tab = (typeof TABS)[number][0]
const fromHash = (): Tab => (TABS.find(t => '#' + t[0] === location.hash)?.[0] ?? 'batches')

export function Console() {
  const [signedIn, setSignedIn] = useState<boolean | null>(null)
  const [tab, setTab] = useState<Tab>(fromHash)
  useEffect(() => {
    api('/overview').then(() => setSignedIn(true)).catch((e: ApiError) => setSignedIn(e.status === 401 ? false : false))
    const f = () => setTab(fromHash())
    addEventListener('hashchange', f)
    return () => removeEventListener('hashchange', f)
  }, [])
  const tick = useLive(!!signedIn)
  const { data } = useApi<Overview>(signedIn ? '/overview' : null, tick)
  if (signedIn === null) return null
  if (!signedIn) return <Login done={() => setSignedIn(true)} />
  if (!data) return null
  const recall = data.recalls[0]
  return (
    <>
      <header className="top">
        <a className="brand" href="#batches">ReachAll</a>
        <nav aria-label="Main">
          {TABS.map(([id, label]) => (
            <a key={id} href={'#' + id} aria-current={tab === id ? 'page' : undefined}>
              {label}{id === 'reviews' && data.reviews > 0 && <b className="count">{data.reviews}</b>}
            </a>
          ))}
        </nav>
        <button className="plain" onClick={() => api('/logout', {}).then(() => setSignedIn(false))}>Sign out</button>
      </header>
      <main>
        {tab === 'batches' && <Batches data={data} />}
        {tab === 'connections' && <Connections tick={tick} />}
        {tab === 'wall' && (recall ? <Wall key={recall.id} id={recall.id} tick={tick} /> : <NoRecall />)}
        {tab === 'reviews' && <Reviews tick={tick} />}
        {tab === 'report' && (recall ? <Report key={recall.id} id={recall.id} tick={tick} /> : <NoRecall />)}
      </main>
    </>
  )
}

const NoRecall = () => (
  <div className="empty"><h1>No recall is running</h1><p>Pick an unsafe batch and start one. Every buyer will show up here.</p><a className="btn" href="#batches">See batches</a></div>
)

function Login({ done }: { done: () => void }) {
  const { data } = useApi<{ demo_password: string | null; public_demo: boolean }>('/public')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const submit = (e: FormEvent) => {
    e.preventDefault()
    api('/login', { password }).then(done).catch(err => setError(err.message))
  }
  const enter = () => api('/login', { password: data!.demo_password }).then(done).catch(err => setError(err.message))
  return (
    <div className="login">
      <div className="label-strip"><h1>A recall is not done when the email is sent.</h1><p>ReachAll keeps going until every buyer is safe, then proves it.</p></div>
      <form onSubmit={submit}>
        {data?.demo_password && <div className="enter">
          <button type="button" className="btn wide" onClick={enter}>Open the live demo</button>
          {data.public_demo && <p className="hint">Shared public demo with made-up buyers. Please don't type real personal details.</p>}
          <ol><li><a href="/shop" target="_blank" rel="noreferrer">Buy a charger</a> in the demo shop.</li><li>Start the recall on the bad batch.</li><li>Open your parcel on the wall and send a proof photo.</li></ol>
        </div>}
        <label htmlFor="pw">Staff password</label>
        <input id="pw" type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} />
        {data?.demo_password && <p className="hint">Staff password for this demo: <b>{data.demo_password}</b></p>}
        {error && <p className="error" role="alert">{error}</p>}
        <button className="btn">Sign in</button>
      </form>
    </div>
  )
}
