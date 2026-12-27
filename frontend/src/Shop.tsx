import { FormEvent, useState } from 'react'
import { api, rupees, useApi } from './api'

export function Shop() {
  const { data: p, error: down, reload } = useApi<any>('/shop')
  const [name, setName] = useState('Demo Visitor')
  const [email, setEmail] = useState('visitor@example.com')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [paid, setPaid] = useState(false)
  if (!p) return <div className="buyer">{down && <p className="error">{down}</p>}</div>
  const pay = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true); setError('')
    try {
      const o = await api('/shop/orders', { name, email })
      const finish = (payment_id = '', signature = '') =>
        api('/shop/paid', { order_id: o.order_id, payment_id, signature }).then(() => setPaid(true)).catch(err => setError(err.message)).finally(() => setBusy(false))
      if (!p.live) return await finish()
      await loadCheckout()
      const box = new (window as any).Razorpay({
        key: p.key_id, order_id: o.order_id, amount: o.amount_paise, currency: 'INR', name: 'Volt Store', description: p.product, prefill: { name, email },
        handler: (r: any) => finish(r.razorpay_payment_id, r.razorpay_signature), modal: { ondismiss: () => setBusy(false) },
      })
      box.open()
    } catch (err) { setError((err as Error).message); setBusy(false); reload() }
  }
  return (
    <div className="buyer">
      <p className="hint">Demo shop. {p.live ? 'Razorpay test mode, no real money moves.' : 'Practice payment, no money moves.'} Keep the made-up name and email if you like.</p>
      <h1>{p.product}</h1>
      <p>{rupees(p.price_paise)}, batch {p.batch}</p>
      {p.blocked ? <section className="hazard"><h2>Off sale</h2><p>This batch is being recalled, so nobody can buy it any more.</p></section>
        : paid ? <section className="result good"><h1>Paid</h1><p>You own one of the bad chargers now. Start the recall in the console and you will be on the wall, outlined in black.</p></section>
        : <form onSubmit={pay}>
          <label htmlFor="n">Name</label><input id="n" required minLength={2} maxLength={80} autoComplete="name" value={name} onChange={e => setName(e.target.value)} />
          <label htmlFor="e">Email</label><input id="e" type="email" required maxLength={120} autoComplete="email" value={email} onChange={e => setEmail(e.target.value)} />
          <button className="btn wide" disabled={busy}>Pay {rupees(p.price_paise)}</button>
        </form>}
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  )
}

function loadCheckout() {
  return new Promise<void>((ok, fail) => {
    if ((window as any).Razorpay) return ok()
    const s = document.createElement('script')
    s.src = 'https://checkout.razorpay.com/v1/checkout.js'
    s.onload = () => ok()
    s.onerror = () => fail(new Error('Razorpay checkout did not load. Check your connection.'))
    document.head.append(s)
  })
}
