import { FormEvent, useEffect, useRef, useState } from 'react'
import { api, useApi } from './api'
import type { Overview, RadarRow } from './Console'

const LEVEL = { alarm: 'Unsafe pattern', watch: 'Worth a look', ok: 'Normal' }

export function Batches({ data }: { data: Overview }) {
  const [pick, setPick] = useState<RadarRow | null>(null)
  const alarm = data.radar.find(r => r.level === 'alarm' && !r.recall_id)
  const most = Math.max(4, ...data.radar.map(r => Math.max(r.complaints, r.expected)))
  return (
    <>
      <div className="page-head">
        <h1>{alarm ? `Batch ${alarm.batch} looks unsafe` : 'Batches'}</h1>
        <p>{alarm
          ? `${alarm.complaints} complaints where about ${Math.max(1, Math.round(alarm.expected))} would be normal for ${alarm.sold} sold. ${alarm.danger} mention danger.`
          : 'Each batch is compared with others of the same product. A batch with far more complaints than its sales explain is flagged.'}</p>
        {alarm && <button className="btn" onClick={() => setPick(alarm)}>Start recall</button>}
      </div>
      <div className="scroll">
        <table className="batches">
          <thead><tr><th>Batch</th><th>Product</th><th className="num">Sold</th><th>Complaints, with the normal level marked</th><th>Reading</th><th><span className="sr">Action</span></th></tr></thead>
          <tbody>
            {data.radar.map(r => (
              <tr key={r.batch} className={r.level}>
                <td className="lot">{r.batch}</td><td>{r.product}</td><td className="num">{r.sold}</td>
                <td><div className="meter" role="img" aria-label={`${r.complaints} complaints, about ${r.expected} expected`}>
                  <i style={{ width: `${(r.complaints / most) * 100}%` }} /><s style={{ left: `${(r.expected / most) * 100}%` }} /><b>{r.complaints}</b></div></td>
                <td>{LEVEL[r.level]}</td>
                <td>{r.recall_id ? <a href="#wall">Being recalled</a> : <button className="plain" onClick={() => setPick(r)}>{r.level === 'alarm' ? 'Start recall' : 'Open'}</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pick && <Launch row={pick} close={() => setPick(null)} />}
    </>
  )
}

function Launch({ row, close }: { row: RadarRow; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const { data } = useApi<{ text: string; severity: number }[]>(`/batches/${row.batch}/complaints`)
  const { data: pub } = useApi<{ demo: boolean }>('/public')
  const [hazard, setHazard] = useState(row.danger ? 'It can overheat, smoke and catch fire while plugged in.' : '')
  const [severity, setSeverity] = useState(row.danger ? 'critical' : 'high')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => ref.current?.showModal(), [])
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      await api('/recalls', { batch: row.batch, hazard, severity })
      if (pub?.demo) await api('/demo/run', { run: true })
      location.hash = 'wall'
    } catch (err) { setError((err as Error).message); setBusy(false) }
  }
  return (
    <dialog ref={ref} onClose={close}>
      <h2>Recall batch {row.batch}</h2>
      <p>{row.product}, {row.sold} sold</p>
      {data && data.length > 0 && <ul className="quotes">{data.slice(0, 5).map((c, i) => <li key={i} className={c.severity === 3 ? 'danger' : ''}>{c.text}</li>)}</ul>}
      <form onSubmit={submit}>
        <label htmlFor="hz">What buyers will be told</label>
        <textarea id="hz" rows={2} required minLength={5} maxLength={200} value={hazard} onChange={e => setHazard(e.target.value)} />
        <label htmlFor="sv">How urgent</label>
        <select id="sv" value={severity} onChange={e => setSeverity(e.target.value)}>
          <option value="critical">Critical: remind after 4 hours, call after 3 messages</option>
          <option value="high">High: remind after 12 hours, call after 4 messages</option>
          <option value="moderate">Moderate: remind after a day, call after 4 messages</option>
        </select>
        <p className="hint">Sales of this batch stop at once and every buyer is messaged.</p>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="row"><button className="btn" disabled={busy}>Start recall</button><button type="button" className="plain" onClick={() => ref.current?.close()}>Cancel</button></div>
      </form>
    </dialog>
  )
}
