// Proyectos locales: los de la carpeta de proyectos y los recientes, con datos leídos de cada archivo.
import { useMemo, useState } from 'react'
import { Ellipsis, FolderOpen, LayoutGrid, List, RefreshCw, Search } from 'lucide-react'
import { bridge, del } from '../../api/client'
import { ContextMenu } from '../../shared/ContextMenu'
import { aspectName, fpsLabel } from './aspect'
import {
  SORT_LABELS, filterProjects, formatDuration, loadPrefs, relativeDate, savePrefs, sortProjects, stateLabel, type HomePrefs,
  type LocalProject, type ProjectSort,
} from './projects'

function thumbUrl(path: string): string {
  const b = bridge()
  const q = new URLSearchParams({ path, ...(b.token ? { token: b.token } : {}) })
  return `${b.apiBase}/api/projects/thumb?${q}`
}

function Thumb({ p }: { p: LocalProject }) {
  const ratio = p.width && p.height ? p.width / p.height : 16 / 9
  // El marco tiene la proporción del proyecto dentro de una caja de 16:9; la imagen es el primer fotograma de su primer clip.
  const frame = ratio >= 16 / 9 ? { width: '100%', aspectRatio: `${ratio}` } : { height: '100%', aspectRatio: `${ratio}` }
  return (
    <div className="pj-thumb" aria-hidden>
      <div className="pj-frame" style={frame}>
        {p.has_thumb && (
          <div
            className="pj-img"
            style={{
              backgroundImage: `url("${thumbUrl(p.path)}")`,
              backgroundSize: p.thumb_kind === 'video' ? '1000% 100%' : 'cover',
            }}
          />
        )}
      </div>
    </div>
  )
}

export function LocalProjects({ projects, projectsDir, loading, error, onReload, onOpen, onOpenOther, onNew }: {
  projects: LocalProject[] | null
  projectsDir: string | null
  loading: boolean
  error: string | null
  onReload: () => void
  onOpen: (p: LocalProject) => void
  onOpenOther: () => void
  onNew: () => void
}) {
  const [prefs, setPrefsState] = useState<HomePrefs>(loadPrefs)
  const [query, setQuery] = useState('')
  const [menu, setMenu] = useState<{ x: number; y: number; p: LocalProject } | null>(null)
  const now = Date.now()
  const setPrefs = (p: HomePrefs) => {
    setPrefsState(p)
    savePrefs(p)
  }
  const shown = useMemo(() => sortProjects(filterProjects(projects ?? [], query), prefs.sort), [projects, query, prefs.sort])
  const b = bridge()

  const meta = (p: LocalProject) =>
    [
      p.width && p.height ? `${p.width}×${p.height} · ${aspectName(p.width, p.height)}` : null,
      fpsLabel(p.fps),
      p.clip_count ? formatDuration(p.duration_s) : p.state === 'ok' || p.state === 'missing_media' ? 'vacío' : null,
    ]
      .filter(Boolean)
      .join(' · ')

  const openable = (p: LocalProject) => p.state !== 'missing' && p.state !== 'damaged'
  const card = (p: LocalProject) => {
    const st = stateLabel(p)
    return (
      <li key={p.path} className={`pj ${openable(p) ? '' : 'dim'}`}>
        <button className="pj-main" onClick={() => onOpen(p)} disabled={!openable(p)} title={p.path}>
          <Thumb p={p} />
          <span className="pj-body">
            <strong className="pj-name">{p.name}</strong>
            <span className="pj-meta">{meta(p)}</span>
            <span className="pj-date">{relativeDate(p.modified_at, now) || (p.state === 'missing' ? p.path : '')}</span>
          </span>
          {st && <span className={`chip ${st.tone} pj-state`}>{st.text}</span>}
        </button>
        <button
          className="icon-btn pj-more"
          aria-label={`Más acciones de ${p.name}`}
          aria-haspopup="menu"
          onClick={(e) => {
            const r = e.currentTarget.getBoundingClientRect()
            setMenu({ x: r.left, y: r.bottom + 2, p })
          }}
        >
          <Ellipsis size={16} aria-hidden />
        </button>
      </li>
    )
  }

  return (
    <section className="local-projects" aria-label="Proyectos locales">
      <div className="lp-head">
        <h2>
          Proyectos locales {projects && <span className="muted">· {projects.length}</span>}
        </h2>
        <span className="spacer" />
        <label className="lp-search">
          <Search size={15} aria-hidden />
          <input type="search" placeholder="Buscar por nombre o carpeta" value={query} onChange={(e) => setQuery(e.target.value)}
            aria-label="Buscar proyectos" />
        </label>
        <select value={prefs.sort} onChange={(e) => setPrefs({ ...prefs, sort: e.target.value as ProjectSort })} aria-label="Ordenar por">
          {(Object.keys(SORT_LABELS) as ProjectSort[]).map((k) => (
            <option key={k} value={k}>
              {SORT_LABELS[k]}
            </option>
          ))}
        </select>
        <span className="seg" role="group" aria-label="Vista">
          <button className={`icon-btn ${prefs.view === 'grid' ? 'on' : ''}`} aria-pressed={prefs.view === 'grid'} title="Cuadrícula"
            aria-label="Ver en cuadrícula" onClick={() => setPrefs({ ...prefs, view: 'grid' })}>
            <LayoutGrid size={16} aria-hidden />
          </button>
          <button className={`icon-btn ${prefs.view === 'list' ? 'on' : ''}`} aria-pressed={prefs.view === 'list'} title="Lista"
            aria-label="Ver en lista" onClick={() => setPrefs({ ...prefs, view: 'list' })}>
            <List size={16} aria-hidden />
          </button>
        </span>
        <button className="icon-btn" onClick={onReload} title="Actualizar la lista" aria-label="Actualizar la lista" disabled={loading}
          aria-busy={loading}>
          <RefreshCw size={16} aria-hidden className={loading ? 'spin' : ''} />
        </button>
        <button className="btn-icon" onClick={onOpenOther}>
          <FolderOpen size={15} aria-hidden />
          Abrir otro…
        </button>
      </div>

      {error && (
        <div className="banner error">
          No se pudo leer la lista de proyectos: {error}{' '}
          <button className="link" onClick={onReload}>
            Reintentar
          </button>
        </div>
      )}
      {!projects && !error && <p className="muted lp-empty">Leyendo los proyectos…</p>}
      {projects && projects.length === 0 && (
        <div className="lp-empty">
          <p>
            <strong>Aún no hay proyectos.</strong>
          </p>
          <p className="muted small">
            Crea el primero o abre un archivo <code>.vedit</code>.{projectsDir && <> Los nuevos se guardan en <code>{projectsDir}</code>.</>}
          </p>
          <div className="row">
            <button className="primary" onClick={onNew}>
              Nuevo proyecto
            </button>
            <button onClick={onOpenOther}>Abrir un proyecto…</button>
          </div>
        </div>
      )}
      {projects && projects.length > 0 && shown.length === 0 && (
        <p className="muted lp-empty">Ningún proyecto coincide con «{query}».</p>
      )}
      {shown.length > 0 && <ul className={`pj-${prefs.view}`}>{shown.map(card)}</ul>}

      {menu && (
        <ContextMenu
          x={menu.x}
          y={menu.y}
          onClose={() => setMenu(null)}
          items={[
            { label: menu.p.is_open ? 'Volver al editor' : 'Abrir', disabled: !openable(menu.p), onSelect: () => onOpen(menu.p) },
            { label: 'Mostrar en la carpeta', disabled: !b.revealPath || menu.p.state === 'missing', onSelect: () => void b.revealPath?.(menu.p.path) },
            { label: 'Copiar la ruta', onSelect: () => void navigator.clipboard?.writeText(menu.p.path).catch(() => undefined) },
            'separator',
            {
              label: 'Quitar de recientes',
              disabled: menu.p.source !== 'recent' || menu.p.is_open,
              onSelect: () =>
                void del(`/api/projects/recent?${new URLSearchParams({ path: menu.p.path })}`).then(onReload).catch(() => onReload()),
            },
          ]}
        />
      )}
    </section>
  )
}
