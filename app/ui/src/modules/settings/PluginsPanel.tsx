import { useState } from 'react'
import { post } from '../../api/client'
import type { PluginInfo } from '../../api/types'
import { Chip } from '../../shared/Chip'
import { useApi } from '../../shared/useApi'

const STATUS: Record<PluginInfo['status'], { text: string; tone: string }> = {
  loaded: { text: 'Cargado', tone: 'ok' },
  needs_approval: { text: 'Requiere aprobación', tone: 'warn' },
  missing_dependency: { text: 'Falta dependencia', tone: 'bad' },
  rejected: { text: 'Rechazado', tone: 'bad' },
}

const TYPE_LABEL: Record<string, string> = {
  effect: 'Efecto',
  transition: 'Transición',
  graphics_template: 'Plantilla de gráficos',
  audio_processor: 'Audio',
  ai_tool: 'Herramienta de IA',
  exporter: 'Exportador',
}

const PERMISSION_LABEL: Record<string, string> = {
  'fs.read:project': 'leer el proyecto',
  'fs.read:media': 'leer los medios',
  'fs.write:cache': 'escribir en la caché',
  'fs.write:temp': 'escribir temporales',
  'fs.write:exports': 'escribir exportaciones',
  gpu: 'usar la GPU',
  network: 'acceder a la red',
}

export function PluginsPanel() {
  const { data, error, reload } = useApi<{ plugins: PluginInfo[] }>('/api/plugins')
  const [busy, setBusy] = useState<string | null>(null)
  const [fail, setFail] = useState<string | null>(null)
  if (error) return <div className="banner error">{error}</div>
  if (!data) return <p className="muted">Cargando…</p>

  const decide = async (p: PluginInfo, action: 'approve' | 'revoke') => {
    if (
      action === 'approve' &&
      !window.confirm(
        `¿Aprobar «${p.name ?? p.id}»?\n\nEs un plugin con CÓDIGO. Se ejecutará en un proceso aparte con límite de tiempo, memoria y sin lanzar otros ` +
          `procesos, y solo recibirá lo que sus permisos permiten (${p.permissions.map((x) => PERMISSION_LABEL[x] ?? x).join(', ') || 'ninguno'}). ` +
          `No es un aislamiento absoluto: aprueba solo plugins en los que confíes. Si cambia su código, tendrás que aprobarlo otra vez.`,
      )
    )
      return
    setBusy(p.id)
    setFail(null)
    try {
      await post(`/api/plugins/${encodeURIComponent(p.id)}/${action}`, {})
      await reload()
    } catch (e) {
      setFail(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  const kinds = ['effect', 'transition', 'graphics_template']
  const counts = kinds.map((k) => `${data.plugins.filter((p) => p.type === k && p.status === 'loaded').length} ${TYPE_LABEL[k].toLowerCase()}s`)

  return (
    <section className="card">
      <h2>Plugins</h2>
      <p className="muted">
        Efectos, transiciones y plantillas de gráficos son plugins <strong>declarativos</strong>: solo datos, no ejecutan código; añadir uno nuevo no
        toca el núcleo. Los plugins con código requieren tu aprobación explícita y se ejecutan en un proceso aislado. Cargados: {counts.join(', ')}.
      </p>
      {fail && <div className="banner error small">{fail}</div>}
      <table>
        <thead>
          <tr>
            <th>Plugin</th>
            <th>Tipo</th>
            <th>Origen</th>
            <th>Permisos</th>
            <th>Estado</th>
            <th>Detalle</th>
          </tr>
        </thead>
        <tbody>
          {data.plugins.map((p) => (
            <tr key={p.path}>
              <td>
                {p.name ?? p.id} {p.version && <code>v{p.version}</code>}
                <br />
                <code>{p.id}</code>
              </td>
              <td>{p.type ? (TYPE_LABEL[p.type] ?? p.type) : '—'}</td>
              <td>{p.source === 'builtin' ? 'Incluido' : 'Usuario'}</td>
              <td>{p.permissions.length ? p.permissions.map((x) => PERMISSION_LABEL[x] ?? x).join(', ') : 'ninguno'}</td>
              <td>
                <Chip text={STATUS[p.status].text} tone={STATUS[p.status].tone} />
                {p.approved !== undefined && (
                  <>
                    {' '}
                    {p.approved ? (
                      <button className="link" disabled={busy === p.id} onClick={() => void decide(p, 'revoke')}>
                        Revocar
                      </button>
                    ) : (
                      p.status !== 'rejected' && (
                        <button className="link" disabled={busy === p.id} onClick={() => void decide(p, 'approve')}>
                          Aprobar…
                        </button>
                      )
                    )}
                  </>
                )}
              </td>
              <td className="reason">{p.errors.join(' ')}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
