// Registro automático de fallos de la ventana (proceso principal de Electron): mismo archivo y formato que el servicio
// (`logs/fallos.jsonl`, una línea JSON por fallo) para que el informe de diagnóstico los junte todos.
import { appendFileSync, mkdirSync, statSync } from 'node:fs'
import { randomBytes } from 'node:crypto'
import path from 'node:path'

const MAX_BYTES = 2_000_000

const CAUSES: [RegExp, string][] = [
  [/render-process-gone|crashed|oom/i, 'La ventana (el proceso de dibujo) se cerró sola: suele ser falta de memoria o un fallo del controlador de video.'],
  [/gpu/i, 'Falló el proceso de la GPU de la ventana: actualiza el controlador de video o cierra otros programas que la usen.'],
  [/health|arranc|ECONNREFUSED|no respondió/i, 'El servicio local no arrancó o se detuvo: revisa logs\\backend.log y logs\\desktop-backend.out.log.'],
]

export function logFailure(root: string, message: string, code: string, detail?: string): void {
  try {
    const dir = path.join(root, 'logs')
    mkdirSync(dir, { recursive: true })
    const file = path.join(dir, 'fallos.jsonl')
    try {
      if (statSync(file).size > MAX_BYTES) return // lo rota el servicio; aquí solo se evita crecer sin límite
    } catch {
      /* el archivo aún no existe */
    }
    const text = `${code} ${message} ${detail ?? ''}`
    appendFileSync(
      file,
      JSON.stringify({
        id: randomBytes(6).toString('hex'),
        ts: new Date().toISOString(),
        level: 'error',
        source: 'electron',
        code,
        message: message.slice(0, 600),
        cause: CAUSES.find(([re]) => re.test(text))?.[1] ?? null,
        detail: detail ? detail.slice(0, 4000) : null,
        stack: null,
        context: { platform: process.platform, electron: process.versions.electron, node: process.versions.node },
      }) + '\n',
      'utf8',
    )
  } catch {
    /* un fallo del registro nunca debe causar otro */
  }
}
