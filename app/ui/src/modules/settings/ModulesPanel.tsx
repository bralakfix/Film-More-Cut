import type { ModuleRegistry } from '../../api/types'
import { Chip } from '../../shared/Chip'
import { MODULE_LABEL } from '../../shared/status'
import { useApi } from '../../shared/useApi'

export function ModulesPanel() {
  const { data, error } = useApi<ModuleRegistry>('/api/modules')
  if (error) return <div className="banner error">{error}</div>
  if (!data) return <p className="muted">Cargando…</p>

  return (
    <section className="card">
      <h2>Estado de los módulos</h2>
      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>Módulo</th>
            <th>Fase</th>
            <th>Estado</th>
            <th>Depende de</th>
            <th>Notas</th>
          </tr>
        </thead>
        <tbody>
          {data.modules.map((m) => {
            const label = MODULE_LABEL[m.status]
            return (
              <tr key={m.id}>
                <td>{m.id}</td>
                <td>{m.name}</td>
                <td>{m.phase}</td>
                <td>
                  <Chip text={label.text} tone={label.tone} />
                </td>
                <td>{m.depends_on.join(', ') || '—'}</td>
                <td className="reason">{m.notes ?? ''}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </section>
  )
}
