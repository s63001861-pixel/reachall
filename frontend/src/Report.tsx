import { useState } from 'react'
import { api, rupees, useApi } from './api'
import { STATUS } from './Wall'

export function Report({ id, tick }: { id: number; tick: number }) {
  const { data: r, reload } = useApi<any>(`/recalls/${id}/report`, tick)
  const { data: pub } = useApi<{ demo: boolean }>('/public')
  const [all, setAll] = useState(false)
  const [error, setError] = useState('')
  if (!r) return null
  const L = r.ledger, open = r.rows.filter((x: any) => x.status !== 'safe')
  const rows = all ? r.rows : open.slice(0, 15)
  return (
    <article className="report">
      <div className="page-head"><h1>Proof report: {r.product}, batch {r.batch}</h1><p>{r.hazard}</p></div>
      <section className={'seal ' + (L.ok ? 'good' : 'bad')} role="status">
        <h2>{L.ok ? 'The record is intact' : 'The record was tampered with'}</h2>
        <p>{L.ok ? `${L.entries} entries, each locked to the one before it.` : `${L.problem}.`}</p>
        <code>{L.head}</code>
      </section>
      <dl className="facts">
        <div><dt>Buyers affected</dt><dd>{r.buyers}</dd></div>
        <div><dt>Read the warning</dt><dd>{r.reached}</dd></div>
        <div><dt>Proved safe</dt><dd>{r.safe}</dd></div>
        <div><dt>Typical time to safe</dt><dd>{r.median_hours === null ? 'None yet' : `${r.median_hours} hours`}</dd></div>
        <div><dt>Refunded</dt><dd>{rupees(r.refunded_paise)}</dd></div>
        <div><dt>Wrong or reused photos</dt><dd>{r.suspicious}</dd></div>
      </dl>
      {r.simulated && <p className="hint">This report contains simulated buyers.</p>}
      <div className="row noprint">
        <a className="btn small" href={`/api/recalls/${id}/report.csv`}>Download CSV</a>
        <button className="btn small line" onClick={() => print()}>Print or save as PDF</button>
        {pub?.demo && <button className="plain" onClick={() => api(`/demo/recalls/${id}/tamper`, {}).then(() => { setError(''); reload() }).catch(e => setError(e.message))}>{L.ok ? 'Demo: secretly edit one record' : 'Demo: put the record back'}</button>}
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      <h2>{all ? 'Every buyer' : open.length ? `${open.length} not safe yet` : 'Nobody is left'}</h2>
      {rows.length > 0 && <div className="scroll"><table><thead><tr><th>Buyer</th><th>Status</th><th>Messages</th><th className="num">Hours to safe</th></tr></thead>
        <tbody>{rows.map((x: any) => <tr key={x.case}><td>{x.name}</td><td>{STATUS.find(s => s[0] === x.status)?.[1]}</td><td>{x.messages.join(', ')}</td><td className="num">{x.hours_to_safe ?? ''}</td></tr>)}</tbody></table></div>}
      <button className="plain noprint" onClick={() => setAll(!all)}>{all ? 'Show only people who are not safe' : `Show all ${r.buyers} buyers`}</button>
    </article>
  )
}
