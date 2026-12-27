import { useEffect, useRef, useState } from 'react'
import { api, rupees, useApi } from './api'

export const STATUS = [
  ['unreached', 'Not reached'], ['contacted', 'Message sent'], ['opened', 'Read the warning'], ['stopped', 'Stopped using it'],
  ['review', 'Photo being checked'], ['escalated', 'Needs a call'], ['safe', 'Safe'],
] as const
const CHANNEL: Record<string, string> = { email: 'email', sms: 'SMS', whatsapp: 'WhatsApp' }
const SEGMENT: Record<string, string> = { web: 'Bought on the website', app: 'Bought in the app', store: 'Bought in a store' }

type Event = { seq: number; kind: string; detail: any; at: number; case: number | null; who: string | null }
type WallData = {
  id: number; batch: string; product: string; hazard: string; status: string; started: number; now: number; running: boolean
  cases: [number, number, number, string, boolean][]; refunded_paise: number; reviews: number; feed: Event[]
  channels: { segment: string; channel: string; wins: number; losses: number }[]
}

export function since(started: number, at: number) {
  const h = Math.max(0, Math.floor((at - started) / 3600))
  return `Day ${Math.floor(h / 24) + 1}, hour ${h % 24}`
}

export function say(e: { kind: string; detail: any }): string {
  const d = e.detail
  switch (e.kind) {
    case 'launched': return `Recall started for ${d.buyers} buyers`
    case 'added': return 'Added: payment arrived after the recall started'
    case 'message': return `Message ${d.number} sent by ${CHANNEL[d.channel] ?? d.channel}`
    case 'opened': return 'Read the warning'
    case 'stopped_using': return 'Confirmed they stopped using it'
    case 'proof': return d.verdict === 'accepted' ? 'Photo accepted, code matches' : `Photo held: ${d.reason.toLowerCase()}`
    case 'review': return d.accepted ? 'Photo approved by staff' : 'Photo rejected by staff'
    case 'escalated': return `No proof after ${d.after} messages, needs a call`
    case 'safe': return 'Safe'
    case 'refund': return d.ok ? `Refunded ${rupees(d.amount_paise)}` : 'Refund failed'
    case 'closed': return 'Every buyer is safe. Recall closed'
    default: return e.kind
  }
}

export function Wall({ id, tick }: { id: number; tick: number }) {
  const { data: w, error } = useApi<WallData>(`/recalls/${id}/wall`, tick)
  const { data: pub } = useApi<{ demo: boolean }>('/public')
  const [open, setOpen] = useState<number | null>(null)
  const [only, setOnly] = useState<number | null>(null)
  if (error) return <p className="error">{error}</p>
  if (!w) return null
  const counts = STATUS.map((_, i) => w.cases.filter(c => c[1] === i).length)
  const safe = counts[6], total = w.cases.length
  return (
    <>
      <section className="hazard">
        <div><h1>{w.product}, batch {w.batch}</h1><p>{w.hazard}</p></div>
        <div className="clock"><strong>{since(w.started, w.now)}</strong>
          {pub?.demo && w.status === 'active' && <button className="btn dark" onClick={() => api('/demo/run', { run: !w.running })}>{w.running ? 'Pause' : 'Run simulation'}</button>}
        </div>
      </section>
      <div className="score">
        <h2>{safe === total ? `All ${total} buyers are safe` : `${safe} of ${total} buyers are safe`}</h2>
        <p>{rupees(w.refunded_paise)} refunded{pub?.demo ? '. Simulated buyers, 1 second is 1 hour.' : ''}</p>
      </div>
      <div className="bar" aria-hidden="true">{[6, 4, 3, 2, 1, 5, 0].map(i => <i key={i} className={'s' + i} style={{ flexGrow: counts[i] }} />)}</div>
      <div className="legend">
        {STATUS.map(([, label], i) => (
          <button key={i} aria-pressed={only === i} onClick={() => setOnly(only === i ? null : i)}><i className={'box s' + i} />{label} <b>{counts[i]}</b></button>
        ))}
      </div>
      <div className="wall">
        {w.cases.map(([cid, st, , , sim]) => (
          <button key={cid} className={`box s${st}${sim ? '' : ' real'}${only !== null && only !== st ? ' dim' : ''}`} title={sim ? undefined : 'Real buyer'}
            aria-label={`Case ${cid}: ${STATUS[st][1]}${sim ? '' : ', real buyer'}`} onClick={() => setOpen(cid)} />
        ))}
      </div>
      {w.reviews > 0 && <p className="nudge"><a href="#reviews">{w.reviews === 1 ? '1 photo needs' : `${w.reviews} photos need`} your decision</a></p>}
      <div className="two">
        <section>
          <h2>What is happening</h2>
          <ol className="feed">{w.feed.map(e => (
            <li key={e.seq}><time>{since(w.started, e.at)}</time><span>{e.who && <button className="plain" onClick={() => setOpen(e.case)}>{e.who}</button>} {say(e)}</span></li>
          ))}</ol>
        </section>
        <Learning rows={w.channels} />
      </div>
      {open !== null && <CaseCard key={open} id={open} tick={tick} started={w.started} close={() => setOpen(null)} />}
    </>
  )
}

function Learning({ rows }: { rows: WallData['channels'] }) {
  const channels = ['email', 'sms', 'whatsapp']
  return (
    <section>
      <h2>What it has learned about reaching people</h2>
      <p className="hint">Share of messages answered. The best channel for each group gets used more as answers come in.</p>
      <table className="learn">
        <thead><tr><td />{channels.map(c => <th key={c}>{c === 'email' ? 'Email' : CHANNEL[c]}</th>)}</tr></thead>
        <tbody>{Object.entries(SEGMENT).map(([seg, label]) => {
          const cells = channels.map(c => rows.find(r => r.segment === seg && r.channel === c) ?? { wins: 0, losses: 0 })
          const rate = cells.map(c => (c.wins + c.losses ? c.wins / (c.wins + c.losses) : 0))
          const top = Math.max(...rate)
          return <tr key={seg}><th>{label}</th>{cells.map((c, i) => {
            const n = c.wins + c.losses
            return <td key={i} className={n && rate[i] === top ? 'top-cell' : ''} style={{ ['--r' as string]: rate[i] }}>{n ? <><b>{Math.round(rate[i] * 100)}%</b><small>of {n}</small></> : <small>no data</small>}</td>
          })}</tr>
        })}</tbody>
      </table>
    </section>
  )
}

function CaseCard({ id, tick, started, close }: { id: number; tick: number; started: number; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const { data: c, reload } = useApi<any>(`/cases/${id}`, tick)
  const [note, setNote] = useState('')
  useEffect(() => ref.current?.showModal(), [])
  return (
    <dialog ref={ref} className="side" onClose={close}>
      {c && <>
        <div className="row spread"><h2>{c.name}</h2><button className="plain" onClick={() => ref.current?.close()}>Close</button></div>
        <p>{STATUS.find(s => s[0] === c.status)?.[1]}{c.simulated ? ' (simulated buyer)' : ' (real buyer)'}</p>
        <dl><dt>Email</dt><dd>{c.email}</dd>{c.phone && <><dt>Phone</dt><dd>{c.phone}</dd></>}<dt>Photo code</dt><dd>{c.code}</dd><dt>Refund</dt><dd>{rupees(c.amount_paise)}, {({ none: 'waiting for proof', queued: 'on its way', sent: 'sent to Razorpay', done: 'paid', failed: 'failed' } as any)[c.refund]}</dd></dl>
        <div className="row">
          <a className="btn small" href={c.link} target="_blank" rel="noreferrer">Open the buyer's page</a>
          {c.status !== 'safe' && c.status !== 'review' && <button className="plain" onClick={() => api(`/cases/${id}/remind`, {}).then(r => { setNote(r.did); reload() }).catch(e => setNote(e.message))}>Send a reminder now</button>}
        </div>
        {note && <p className="hint" role="status">Done: {note}</p>}
        {c.proofs.map((p: any) => <figure key={p.id}><img src={`/api/proofs/${p.id}/photo`} alt={`Proof photo from ${c.name}`} /><figcaption>{p.reason}</figcaption></figure>)}
        <h3>History</h3>
        <ol className="feed">{c.history.map((e: any, i: number) => <li key={i}><time>{since(started, e.at)}</time><span>{say(e)}</span></li>)}</ol>
      </>}
    </dialog>
  )
}
