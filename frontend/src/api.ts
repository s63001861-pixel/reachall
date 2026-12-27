import { useCallback, useEffect, useState } from 'react'

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message) }
}

export async function api<T = any>(path: string, body?: unknown): Promise<T> {
  const form = body instanceof FormData
  const res = await fetch('/api' + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'x-requested-with': 'reachall', ...(body !== undefined && !form ? { 'content-type': 'application/json' } : {}) },
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  }).catch(() => { throw new ApiError('Cannot reach the server. Check your connection and try again.', 0) })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const d = data.detail
    throw new ApiError(typeof d === 'string' ? d : Array.isArray(d) ? `Check the ${d[0]?.loc?.at(-1)} field.` : 'Something failed on the server. Try again.', res.status)
  }
  return data
}

/** Loads data, and loads it again whenever `tick` changes. */
export function useApi<T = any>(path: string | null, tick = 0) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(async () => {
    if (!path) return
    try { setData(await api<T>(path)); setError('') } catch (e) { setError((e as Error).message) }
  }, [path])
  useEffect(() => { load() }, [load, tick])
  return { data, error, reload: load }
}

/** A number that goes up each time something changes on the server. */
export function useLive(on: boolean) {
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (!on) return
    const es = new EventSource('/api/stream')
    es.onmessage = () => setTick(t => t + 1)
    return () => es.close()
  }, [on])
  return tick
}

export const rupees = (paise: number) => '₹' + Math.round(paise / 100).toLocaleString('en-IN')
