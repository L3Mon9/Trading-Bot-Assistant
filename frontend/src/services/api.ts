export const token = () => sessionStorage.getItem('vector_api_token') || ''

export async function api<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = {}
  if (token()) headers.Authorization = `Bearer ${token()}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const response = await fetch(`/api${path}`, {method, headers, body: body !== undefined ? JSON.stringify(body) : undefined, signal})
  const result = await response.json()
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : JSON.stringify(result.detail))
  return result as T
}

export async function importCsv(file: File, symbol: string, interval: string) {
  const response = await fetch(`/api/market/import?symbol=${symbol}&interval=${interval}`, {method: 'POST', headers: {'Content-Type': 'text/csv', Authorization: `Bearer ${token()}`}, body: file})
  const result = await response.json()
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'CSV import failed')
  return result
}
