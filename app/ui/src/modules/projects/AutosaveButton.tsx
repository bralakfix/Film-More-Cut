// Botón de la barra superior: activa las copias automáticas; la flecha elige el intervalo o hace una copia ya.
import { useCallback, useEffect, useRef, useState } from 'react'
import { ChevronDown, DatabaseBackup } from 'lucide-react'
import { api, bridge, post, put } from '../../api/client'
import { ContextMenu } from '../../shared/ContextMenu'
import { useProject } from '../../state/project'
import { autosaveMenu, autosaveTitle, type AutosaveStatus } from './autosave'

const REFRESH_MS = 30_000

export function AutosaveButton({ projectPath }: { projectPath: string }) {
  const { setError } = useProject()
  const [status, setStatus] = useState<AutosaveStatus | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null)
  const more = useRef<HTMLButtonElement>(null)

  const run = useCallback(
    (p: Promise<AutosaveStatus>) =>
      void p
        .then((s) => {
          setStatus(s)
          setNow(Date.now())
        })
        .catch((e: Error) => setError(e.message)),
    [setError],
  )

  useEffect(() => {
    const refresh = () => void api<AutosaveStatus>('/api/autosave').then(setStatus).catch(() => undefined).finally(() => setNow(Date.now()))
    refresh()
    const id = window.setInterval(refresh, REFRESH_MS)
    return () => window.clearInterval(id)
  }, [projectPath])

  if (!status) return null
  const b = bridge()
  const folder = status.last_copy?.path
  return (
    <span className="autosave">
      <button
        className={`icon-btn autosave-toggle ${status.enabled ? 'on' : ''}`}
        aria-pressed={status.enabled}
        aria-label="Guardado automático: copias de seguridad periódicas"
        title={autosaveTitle(status, now)}
        onClick={() => run(put('/api/autosave', { enabled: !status.enabled }))}
      >
        <DatabaseBackup size={16} aria-hidden />
        {status.enabled && <span className="autosave-label">{status.minutes} min</span>}
        {status.error && <span className="autosave-error" aria-hidden />}
      </button>
      <button
        ref={more}
        className="icon-btn autosave-more"
        aria-label="Opciones de las copias automáticas"
        aria-haspopup="menu"
        title="Intervalo y copia inmediata"
        onClick={() => {
          const r = more.current?.getBoundingClientRect()
          if (r) setMenu({ x: r.left, y: r.bottom + 2 })
        }}
      >
        <ChevronDown size={12} aria-hidden />
      </button>
      {menu && (
        <ContextMenu
          x={menu.x}
          y={menu.y}
          onClose={() => setMenu(null)}
          items={autosaveMenu(status, {
            setMinutes: (minutes) => run(put('/api/autosave', { minutes })),
            copyNow: () => run(post('/api/autosave/now')),
            reveal: b.revealPath && folder ? () => void b.revealPath!(folder) : null,
          })}
        />
      )}
    </span>
  )
}
