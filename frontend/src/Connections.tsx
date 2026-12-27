import { useState } from 'react'
import { api, useApi } from './api'

export function Connections({ tick }: { tick: number }) {
  const { data: c, reload } = useApi<any>('/connections', tick)
  const { data: pub } = useApi<{ demo: boolean }>('/public')
  const [error, setError] = useState('')
  if (!c) return null
  const total = (kind: string, status: string) => c.jobs.filter((j: any) => j.kind === kind && j.status === status).reduce((a: number, j: any) => a + j.count, 0)
  const rows = [
    ['Razorpay', c.razorpay, 'refund', 'Takes test payments and sends refunds', 'RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET'],
    ['HubSpot', c.hubspot, 'hubspot', 'Opens a ticket when a buyer needs a call', 'HUBSPOT_TOKEN'],
    ['Email', c.email, 'message', 'Sends the warnings. SMS and WhatsApp are always simulated', 'SMTP_HOST, SMTP_USER and SMTP_PASSWORD'],
    ['n8n', c.n8n, 'n8n', 'Gets an event for each alarm, launch, escalation and close', 'N8N_WEBHOOK_URL and N8N_SIGNING_SECRET'],
  ] as const
  const m = c.model
  const reset = () => { if (confirm('Delete this demo and start again?')) api('/demo/reset', {}).then(() => { location.hash = 'batches' }).catch(e => setError(e.message)) }
  return (
    <>
      <div className="page-head"><h1>Connections</h1><p>A service without keys runs in practice mode: everything works, nothing leaves this server. Simulated buyers always use practice mode.</p></div>
      <div className="scroll"><table><thead><tr><th>Service</th><th>Mode</th><th>What it does</th><th className="num">Done</th></tr></thead>
        <tbody>{rows.map(([name, on, kind, what, keys]) => <tr key={name}><td><b>{name}</b></td><td>{on ? <span className="tag live">Live</span> : <span className="tag">Practice</span>}</td><td>{what}{!on && <small className="keys">To go live, set {keys} in the .env file.</small>}</td><td className="num">{total(kind, 'done')}</td></tr>)}</tbody></table></div>
      <p>The chase loop is run by {c.engine === 'n8n' ? 'n8n' : 'this server'}.</p>
      {error && <p className="error" role="alert">{error}</p>}
      {c.failed.length > 0 && <><h2>Failed jobs</h2><ul className="failed">{c.failed.map((f: any) => <li key={f.id}><span>{f.kind}: {f.why}</span><button className="plain" onClick={() => api(`/jobs/${f.id}/retry`, {}).then(reload).catch(e => setError(e.message))}>Try again</button></li>)}</ul></>}
      {m && <section className="model"><h2>How good is the code reader?</h2>
        <p>It reads {(m.digit_test_accuracy * 100).toFixed(1)}% of {m.digit_test_images.toLocaleString('en-IN')} single handwritten digits it never saw in training. On {m.photos_clean.photos} whole photos it got all four digits right {(m.photos_clean.whole_code_correct * 100).toFixed(0)}% of the time. When it is unsure, a person decides.</p>
        <p className="hint">{m.note}</p></section>}
      {pub?.demo && <section><h2>Demo</h2><div className="row"><a className="btn small" href="/shop" target="_blank">Open the shop</a><button className="btn small line" onClick={reset}>Reset the demo</button></div></section>}
    </>
  )
}
