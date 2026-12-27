import { ChangeEvent, useEffect, useState } from 'react'
import { api, rupees } from './api'

type View = { name: string; product: string; batch: string; hazard: string; disable_step: string; status: string; code: string; refund: string; amount_paise: number; rejected: boolean }

export function Buyer({ token }: { token: string }) {
  const [v, setV] = useState<View | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const run = async (what: string, body?: unknown) => {
    setBusy(true)
    try { setV(await api(`/r/${token}${what}`, body)); setError('') } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  useEffect(() => { run('/opened', {}) }, [])
  const waiting = v && (v.status === 'review' || (v.status === 'safe' && v.refund !== 'done'))
  useEffect(() => {
    if (!waiting) return
    const t = setInterval(() => api(`/r/${token}`).then(setV).catch(() => {}), 3000)
    return () => clearInterval(t)
  }, [waiting])
  const upload = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    const f = new FormData()
    f.append('photo', file)
    e.target.value = ''
    run('/proof', f)
  }
  const [demo, setDemo] = useState(false)
  const [sample, setSample] = useState('')
  useEffect(() => { api('/public').then(p => setDemo(p.demo)).catch(() => {}) }, [])
  const trySample = async (wrong: boolean) => {
    setBusy(true); setError('')
    try {
      const res = await fetch(`/api/r/${token}/sample${wrong ? '?wrong=true' : ''}`)
      if (!res.ok) throw new Error('Could not make a sample photo. Wait a minute and try again.')
      const blob = await res.blob()
      setSample(URL.createObjectURL(blob))
      const f = new FormData()
      f.append('photo', blob, 'sample.jpg')
      await run('/proof', f)
    } catch (e) { setError((e as Error).message); setBusy(false) }
  }
  if (!v) return <div className="buyer">{error && <p className="error">{error}</p>}</div>
  const stopped = v.status === 'stopped'
  return (
    <div className="buyer">
      {v.status === 'safe' ? (
        <section className="result good"><h1>Thank you, {v.name}. You are safe.</h1><p>{v.refund === 'done' ? `Your ${rupees(v.amount_paise)} refund has been sent to the way you paid.` : v.refund === 'failed' ? 'Your refund hit a problem. Our team is on it, you do not need to do anything.' : `Your ${rupees(v.amount_paise)} refund is being sent.`}</p></section>
      ) : v.status === 'review' ? (
        <section className="result"><h1>We have your photo</h1><p>A person is checking it. This page updates by itself. Please keep the {v.product} switched off.</p></section>
      ) : <>
        <section className="hazard"><h1>Stop using your {v.product}</h1><p>{v.hazard}</p><p>Batch {v.batch}</p></section>
        <ol className="steps">
          <li className={stopped ? 'done' : 'now'}>
            <h2>Make it safe</h2><p>{v.disable_step}.</p>
            {!stopped && <button className="btn wide" disabled={busy} onClick={() => run('/stopped', {})}>I have stopped using it</button>}
          </li>
          <li className={stopped ? 'now' : ''}>
            <h2>Send a photo, get {rupees(v.amount_paise)} back</h2>
            {stopped && <>
              {v.rejected && <p className="error">Your last photo could not be accepted. Here is a new code.</p>}
              <p>Write this code on white paper with a dark pen. Leave gaps between the numbers. Put it next to the {v.product} and take a photo.</p>
              <div className="code" aria-label={`Code ${v.code.split('').join(' ')}`}>{v.code.split('').map((d, i) => <span key={i}>{d}</span>)}</div>
              <label className={'btn wide' + (busy ? ' off' : '')}>{busy ? 'Checking your photo' : 'Take or choose a photo'}<input type="file" accept="image/jpeg,image/png,image/webp" className="sr" disabled={busy} onChange={upload} /></label>
              {demo && <div className="samples">
                <p className="hint">No paper nearby? Let the demo draw a photo and watch the reader judge it.</p>
                <button className="btn wide alt" disabled={busy} onClick={() => trySample(false)}>Use a sample photo</button>
                <button className="plain" disabled={busy} onClick={() => trySample(true)}>Try to cheat with a wrong code</button>
              </div>}
            </>}
          </li>
        </ol>
        <p className="hint">We never ask for your card number, UPI PIN or a payment.</p>
      </>}
      {sample && <figure><img src={sample} alt="The sample photo that was sent" /><figcaption>The sample photo the reader was given.</figcaption></figure>}
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  )
}
