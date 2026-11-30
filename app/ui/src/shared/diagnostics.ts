// Registro automático de fallos de la interfaz: se envían al servicio local, que los guarda en logs/fallos.jsonl con su
// causa probable. Nunca lanzan errores ni se reenvían en bucle (si el servicio no responde, el fallo se descarta).

// No importa el cliente de la API (él importa este módulo): lee el puente de Electron directamente.
const bridge = (): { apiBase: string; token: string } => window.vedit ?? { apiBase: '', token: '' }

const sent = new Map<string, { start: number; count: number }>()
const WINDOW_MS = 30_000
const MAX_PER_WINDOW = 3

export interface FailureReport {
  source: 'ui' | 'player'
  message: string
  code?: string
  detail?: string
  stack?: string
  context?: Record<string, unknown>
}

export function reportFailure(report: FailureReport): void {
  try {
    const key = `${report.source}|${report.code ?? ''}|${report.message.slice(0, 120)}`
    const now = Date.now()
    const entry = sent.get(key)
    if (entry && now - entry.start < WINDOW_MS) {
      if (entry.count >= MAX_PER_WINDOW) return // los repetidos se descartan aquí (el servicio también los limita)
      entry.count += 1
    } else {
      sent.set(key, { start: now, count: 1 })
    }
    const b = bridge()
    void fetch(b.apiBase + '/api/diagnostics/failure', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...(b.token ? { 'X-Vedit-Token': b.token } : {}) },
      body: JSON.stringify({
        ...report,
        context: {
          ...report.context,
          page: location.pathname,
          online: navigator.onLine,
          videoElements: document.querySelectorAll('video').length,
          userAgent: navigator.userAgent,
        },
      }),
    }).catch(() => undefined)
  } catch {
    /* un fallo del registro nunca debe causar otro */
  }
}

/** Describe un error de un elemento de video/audio (el motivo real está en `error.code`). */
export function describeMediaError(el: HTMLMediaElement): { message: string; context: Record<string, unknown> } {
  const names: Record<number, string> = { 1: 'ABORTED', 2: 'NETWORK', 3: 'DECODE', 4: 'SRC_NOT_SUPPORTED' }
  const e = el.error
  return {
    message: `MediaError code ${e?.code ?? '?'}: ${names[e?.code ?? 0] ?? 'desconocido'}${e?.message ? ` (${e.message})` : ''}`,
    context: {
      networkState: el.networkState,
      readyState: el.readyState,
      currentTime: el.currentTime,
      duration: Number.isFinite(el.duration) ? el.duration : null,
      src: el.currentSrc.replace(/token=[^&]+/, 'token=…'),
    },
  }
}

let installed = false
/** Captura los errores globales de la ventana (no controlados y promesas rechazadas). */
export function installGlobalFailureHandlers(): void {
  if (installed) return
  installed = true
  window.addEventListener('error', (e) => {
    // Los errores de carga de recursos (img/video) llegan sin mensaje de script: los de medios ya se informan aparte.
    if (!e.message) return
    reportFailure({ source: 'ui', message: e.message, stack: e.error instanceof Error ? e.error.stack : undefined, context: { file: e.filename, line: e.lineno } })
  })
  window.addEventListener('unhandledrejection', (e) => {
    const r = e.reason
    reportFailure({
      source: 'ui',
      message: r instanceof Error ? `${r.name}: ${r.message}` : String(r),
      code: 'ui.unhandled_rejection',
      stack: r instanceof Error ? r.stack : undefined,
    })
  })
}
