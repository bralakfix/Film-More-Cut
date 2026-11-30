// Cliente de la API local. En Electron, el preload expone la URL, el token de la sesión y
// los diálogos nativos; en modo navegador (desarrollo) se usa el proxy de Vite sin token.

import { reportFailure } from '../shared/diagnostics'

export interface VeditBridge {
  apiBase: string
  token: string
  pickMedia?: () => Promise<string[]>
  pickProject?: () => Promise<string | null>
  pickFolder?: () => Promise<string | null>
  pathForFile?: (file: File) => string
  revealPath?: (path: string) => Promise<void>
}

declare global {
  interface Window {
    vedit?: VeditBridge
  }
}

export class ApiError extends Error {
  constructor(
    public code: string,
    message: string,
    public status: number,
  ) {
    super(message)
  }
}

export function bridge(): VeditBridge {
  return window.vedit ?? { apiBase: '', token: '' }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const b = bridge()
  const headers: Record<string, string> = b.token ? { 'X-Vedit-Token': b.token } : {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  let res: Response
  try {
    res = await fetch(b.apiBase + path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (e) {
    // Sin respuesta del servicio local (detenido, ocupado o conexiones agotadas): se registra con la ruta que falló.
    if (!path.startsWith('/api/diagnostics/')) {
      reportFailure({ source: 'ui', message: `Sin respuesta del servicio: ${method} ${path}`, code: 'ui.no_response', detail: String(e), context: { route: `${method} ${path}` } })
    }
    throw e
  }
  if (!res.ok) {
    let err: { code?: string; user_message?: string; detail?: string } = {}
    try {
      err = await res.json()
    } catch {
      /* respuesta sin JSON */
    }
    throw new ApiError(err.code ?? 'http.error', err.user_message ?? `Error ${res.status}`, res.status)
  }
  return (await res.json()) as T
}

export const api = <T>(path: string) => request<T>('GET', path)
export const post = <T>(path: string, body: unknown = {}) => request<T>('POST', path, body)
export const del = <T>(path: string) => request<T>('DELETE', path)
export const patch = <T>(path: string, body: unknown) => request<T>('PATCH', path, body)
export const put = <T>(path: string, body: unknown) => request<T>('PUT', path, body)

export function exportUrl(jobId: string): string {
  const b = bridge()
  const q = b.token ? `?token=${encodeURIComponent(b.token)}` : ''
  return `${b.apiBase}/api/exports/${encodeURIComponent(jobId)}/stream${q}`
}

/** URL directa (para <video>, <img>): el token va en la consulta porque no se pueden añadir cabeceras. */
export function mediaUrl(mediaId: string, kind: 'stream' | 'thumbs' | 'waveform'): string {
  const b = bridge()
  const q = b.token ? `?token=${encodeURIComponent(b.token)}` : ''
  return `${b.apiBase}/api/media/${encodeURIComponent(mediaId)}/${kind}${q}`
}

/** URL de un archivo de fuente incluido (las lee el trabajador de libass; el token va en la consulta). */
export function fontUrl(family: string, style: string): string {
  const b = bridge()
  const q = b.token ? `?token=${encodeURIComponent(b.token)}` : ''
  return `${b.apiBase || location.origin}/api/fonts/${encodeURIComponent(family)}/${encodeURIComponent(style)}${q}`
}

/** Audio de la comparación A/B (antes/después de un procesamiento); el token va en la consulta porque <audio> no envía cabeceras. */
export function abUrl(key: string, which: 'a' | 'b'): string {
  const b = bridge()
  const q = b.token ? `?token=${encodeURIComponent(b.token)}` : ''
  return `${b.apiBase}/api/audio/ab/${encodeURIComponent(key)}/${which}.wav${q}`
}

/** Vista previa renderizada de un tramo (el token va en la consulta, como en <video>). */
export function previewRenderUrl(key: string): string {
  const b = bridge()
  const q = b.token ? `?token=${encodeURIComponent(b.token)}` : ''
  return `${b.apiBase}/api/preview-render/${encodeURIComponent(key)}.mp4${q}`
}

export function eventsUrl(): string {
  const b = bridge()
  const base = b.apiBase ? b.apiBase.replace(/^http/, 'ws') : `ws://${location.host}`
  return `${base}/api/events${b.token ? `?token=${encodeURIComponent(b.token)}` : ''}`
}
