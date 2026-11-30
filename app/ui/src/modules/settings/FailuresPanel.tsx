import { useCallback, useEffect, useState } from 'react'
import { api, bridge, del, post } from '../../api/client'
import { Chip } from '../../shared/Chip'

interface Failure {
  id: string
  ts: string
  level: 'error' | 'warning'
  source: string
  code: string | null
  message: string
  cause: string | null
  detail: string | null
  stack: string | null
  context: Record<string, unknown>
  repeated_before?: number
}
interface Check {
  id: string
  name: string
  status: 'ok' | 'aviso' | 'fallo'
  detail: string
  cause: string | null
  seconds: number
}
interface SelfTest {
  status: 'ok' | 'aviso' | 'fallo'
  ran_at: string
  checks: Check[]
}

const SOURCE: Record<string, string> = {
  backend: 'Servicio', job: 'Tarea', ui: 'Interfaz', player: 'Reproductor', electron: 'Ventana', selftest: 'Prueba',
}
const TONE: Record<string, string> = { ok: 'ok', aviso: 'warn', fallo: 'bad' }

/** Fallos registrados automáticamente, prueba de diagnóstico e informe para compartir. */
export function FailuresPanel() {
  const [failures, setFailures] = useState<Failure[]>([])
  const [file, setFile] = useState('')
  const [onlyErrors, setOnlyErrors] = useState(true)
  const [test, setTest] = useState<SelfTest | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(null)

  const load = useCallback(async () => {
    const r = await api<{ failures: Failure[]; file: string }>(`/api/diagnostics/failures?limit=200${onlyErrors ? '&level=error' : ''}`)
    setFailures(r.failures)
    setFile(r.file)
  }, [onlyErrors])
  useEffect(() => {
    void load().catch(() => undefined)
  }, [load])

  const run = async (name: string, fn: () => Promise<void>) => {
    setBusy(name)
    setNotice(null)
    try {
      await fn()
    } catch (e) {
      setNotice(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
      void load().catch(() => undefined)
    }
  }

  return (
    <>
      <section className="card">
        <h2>Prueba de diagnóstico</h2>
        <p className="muted small">
          Comprueba de verdad lo que suele fallar: carpetas, espacio, FFmpeg, GPU, modelos y cada medio del proyecto abierto (existe, no cambió y se decodifica al principio, en medio y al final). Puede tardar un poco con videos grandes.
        </p>
        <div className="row wrap">
          <button className="primary" disabled={busy !== null} onClick={() => void run('test', async () => setTest(await post<SelfTest>('/api/diagnostics/selftest')))}>
            {busy === 'test' ? 'Probando…' : 'Ejecutar la prueba'}
          </button>
          <button
            disabled={busy !== null}
            onClick={() =>
              void run('bundle', async () => {
                const r = await post<{ path: string; size_bytes: number }>('/api/diagnostics/bundle')
                setNotice(`Informe guardado: ${r.path} (${(r.size_bytes / 1024).toFixed(0)} KB). Incluye los fallos, la prueba, el equipo y el registro; puede tener rutas de tus archivos.`)
                void bridge().revealPath?.(r.path)
              })
            }
          >
            {busy === 'bundle' ? 'Preparando…' : 'Guardar informe de diagnóstico (.zip)'}
          </button>
        </div>
        {notice && <div className="banner small">{notice}</div>}
        {test && (
          <div data-testid="selftest">
            <p>
              <Chip text={test.status === 'ok' ? 'Todo bien' : test.status === 'aviso' ? 'Con avisos' : 'Con fallos'} tone={TONE[test.status]} />
            </p>
            <ul className="check-list">
              {test.checks.map((c) => (
                <li key={c.id}>
                  <Chip text={c.status === 'ok' ? 'OK' : c.status === 'aviso' ? 'Aviso' : 'Fallo'} tone={TONE[c.status]} /> <strong>{c.name}</strong>{' '}
                  <span className="muted small">{c.detail}</span>
                  {c.cause && <div className={`small ${c.status === 'fallo' ? 'bad-text' : 'warn-text'}`}>→ {c.cause}</div>}
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <section className="card">
        <h2>Fallos registrados</h2>
        <p className="muted small">
          Cada fallo se guarda solo, con su causa probable y el contexto, en <code>{file || 'logs\\fallos.jsonl'}</code>.
        </p>
        <div className="row wrap small">
          <label className="check">
            <input type="checkbox" checked={onlyErrors} onChange={(e) => setOnlyErrors(e.target.checked)} /> Solo errores (sin avisos habituales)
          </label>
          <span className="spacer" />
          <button onClick={() => void load()}>Actualizar</button>
          <button
            className="danger"
            disabled={failures.length === 0}
            onClick={() => {
              if (window.confirm('¿Vaciar el registro de fallos? Los informes ya guardados no se tocan.')) void run('clear', async () => void (await del('/api/diagnostics/failures')))
            }}
          >
            Vaciar
          </button>
        </div>
        {failures.length === 0 && <p className="muted">No hay fallos registrados.</p>}
        <ul className="failure-list">
          {failures.map((f) => (
            <li key={f.id} className="failure">
              <div className="row wrap small">
                <Chip text={f.level === 'error' ? 'Error' : 'Aviso'} tone={f.level === 'error' ? 'bad' : 'warn'} />
                <Chip text={SOURCE[f.source] ?? f.source} tone="info" />
                <span className="muted">{new Date(f.ts).toLocaleString('es-MX')}</span>
                {f.code && <code>{f.code}</code>}
                {f.repeated_before ? <span className="muted">(se repitió {f.repeated_before} veces antes)</span> : null}
              </div>
              <div>{f.message}</div>
              {f.cause && <div className="small warn-text">Causa probable: {f.cause}</div>}
              <button className="link small" onClick={() => setOpen(open === f.id ? null : f.id)}>
                {open === f.id ? 'Ocultar el detalle' : 'Ver el detalle'}
              </button>
              {open === f.id && (
                <pre className="small failure-detail">
                  {JSON.stringify({ detalle: f.detail, contexto: f.context }, null, 2)}
                  {f.stack ? `\n\n${f.stack}` : ''}
                </pre>
              )}
            </li>
          ))}
        </ul>
      </section>
    </>
  )
}
