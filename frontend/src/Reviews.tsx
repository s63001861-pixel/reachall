import { useState } from 'react'
import { api, rupees, useApi } from './api'

type Item = { id: number; case: number; name: string; expected: string; read: string; confidence: number; reason: string; amount_paise: number; twin_proof: number | null }

export function Reviews({ tick }: { tick: number }) {
  const { data, reload } = useApi<Item[]>('/reviews', tick)
  const [error, setError] = useState('')
  if (!data) return null
  if (!data.length) return <div className="empty"><h1>No photos waiting</h1><p>Clear photos with the right code are approved by themselves. Anything doubtful lands here.</p></div>
  const decide = (id: number, accept: boolean) => api(`/reviews/${id}`, { accept }).then(() => setError('')).catch(e => setError(e.message)).finally(reload)
  return (
    <>
      <div className="page-head"><h1>{data.length === 1 ? '1 photo needs' : `${data.length} photos need`} your decision</h1><p>Approving sends the refund. Rejecting asks the buyer for a new photo with a new code.</p></div>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="reviews">
        {data.map(p => (
          <article key={p.id}>
            <div className="shots"><img src={`/api/proofs/${p.id}/photo`} alt={`Photo from ${p.name}`} />{p.twin_proof && <img src={`/api/proofs/${p.twin_proof}/photo`} alt="The earlier photo it matches" />}</div>
            <div>
              <h2>{p.reason}</h2>
              <p>{p.name}, refund {rupees(p.amount_paise)}</p>
              <p className="codes">Their code <b>{p.expected}</b> The reader saw <b>{p.read || 'nothing'}</b>{p.read && <small> {Math.round(p.confidence * 100)}% sure</small>}</p>
              <div className="row"><button className="btn small" onClick={() => decide(p.id, true)}>Approve</button><button className="btn small line" onClick={() => decide(p.id, false)}>Reject</button></div>
            </div>
          </article>
        ))}
      </div>
    </>
  )
}
