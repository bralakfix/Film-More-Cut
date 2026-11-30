// Caja de herramientas: todas las herramientas del catálogo, con búsqueda, filtros y favoritos.
import { useMemo, useState } from 'react'
import { Info, Search, Star } from 'lucide-react'
import { CATEGORIES, STATUS_LABEL, TOOLS, type Tool, type ToolCategory, type ToolStatus } from './catalog'
import { NO_FILTER, filterTools, unmetRequirements, type Availability, type ToolFilter } from './filter'

const FAV_KEY = 'vedit.toolbox.favorites.v1'

function loadFavorites(): Set<string> {
  try {
    const ids = JSON.parse(localStorage.getItem(FAV_KEY) ?? '[]') as unknown
    return new Set(Array.isArray(ids) ? ids.filter((x): x is string => typeof x === 'string') : [])
  } catch {
    return new Set()
  }
}

function saveFavorites(ids: Set<string>) {
  try {
    localStorage.setItem(FAV_KEY, JSON.stringify([...ids]))
  } catch {
    /* sin almacenamiento: no se recuerdan */
  }
}

const categoryLabel = (id: ToolCategory) => CATEGORIES.find((c) => c.id === id)?.label ?? id

export function ToolCard({ tool, favorite, onToggleFavorite, onOpen, onInfo, availability }: {
  tool: Tool
  favorite: boolean
  onToggleFavorite: () => void
  onOpen: () => void
  onInfo: () => void
  availability: Availability | null
}) {
  const lacking = unmetRequirements(tool, availability).filter((u) => !u.optional)
  return (
    <li className="tool-card">
      <button className="tool-main" onClick={onOpen} aria-describedby={`tool-desc-${tool.id}`}>
        <span className={`tool-art cat-${tool.category}`} aria-hidden>
          <tool.icon size={34} strokeWidth={1.6} />
        </span>
        <span className="tool-body">
          <strong className="tool-name">{tool.name}</strong>
          <span className="tool-desc" id={`tool-desc-${tool.id}`}>
            {tool.description}
          </span>
          <span className="tool-foot">
            <span className="muted">{categoryLabel(tool.category)}</span>
            <span className={`tool-status st-${tool.status}`}>{STATUS_LABEL[tool.status]}</span>
          </span>
          {lacking.length > 0 && (tool.status === 'ready' || tool.status === 'partial') && (
            <span className="tool-lacking">Falta: {lacking.map((l) => l.label).join(', ')}</span>
          )}
        </span>
      </button>
      {tool.ai && <span className="tool-ai" title="Usa inteligencia artificial local">IA</span>}
      <button className={`icon-btn tool-fav ${favorite ? 'on' : ''}`} onClick={onToggleFavorite} aria-pressed={favorite}
        aria-label={favorite ? `Quitar «${tool.name}» de favoritas` : `Marcar «${tool.name}» como favorita`}>
        <Star size={15} aria-hidden fill={favorite ? 'currentColor' : 'none'} />
      </button>
      <button className="icon-btn tool-info" onClick={onInfo} aria-label={`Detalles de «${tool.name}»`} title="Detalles y estado">
        <Info size={15} aria-hidden />
      </button>
    </li>
  )
}

export function ToolboxScreen({ availability, onOpen, onInfo }: {
  availability: Availability | null
  onOpen: (t: Tool) => void
  onInfo: (t: Tool) => void
}) {
  const [filter, setFilter] = useState<ToolFilter>(NO_FILTER)
  const [favorites, setFavorites] = useState(loadFavorites)
  const shown = useMemo(() => filterTools(TOOLS, filter, favorites), [filter, favorites])
  const usable = TOOLS.filter((t) => t.status === 'ready').length
  const set = (patch: Partial<ToolFilter>) => setFilter((f) => ({ ...f, ...patch }))
  const toggleFav = (id: string) =>
    setFavorites((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      saveFavorites(next)
      return next
    })

  return (
    <div className="toolbox-screen">
      <header className="tb-head">
        <h1>Caja de herramientas</h1>
        <p className="muted small">
          {TOOLS.length} herramientas · {usable} funcionales. Cada una muestra su estado real; las que aún no existen explican qué
          falta.
        </p>
      </header>
      <div className="tb-filters">
        <label className="lp-search grow">
          <Search size={15} aria-hidden />
          <input type="search" placeholder="Buscar por nombre o descripción" value={filter.query}
            onChange={(e) => set({ query: e.target.value })} aria-label="Buscar herramientas" />
        </label>
        <select value={filter.ai} onChange={(e) => set({ ai: e.target.value as ToolFilter['ai'] })} aria-label="Inteligencia artificial">
          <option value="all">Con y sin IA</option>
          <option value="ai">Solo con IA</option>
          <option value="no-ai">Solo sin IA</option>
        </select>
        <select value={filter.status} onChange={(e) => set({ status: e.target.value as ToolFilter['status'] })} aria-label="Estado">
          <option value="all">Todos los estados</option>
          <option value="usable">Se pueden usar ya</option>
          {(Object.keys(STATUS_LABEL) as ToolStatus[]).map((s) => (
            <option key={s} value={s}>
              {STATUS_LABEL[s]}
            </option>
          ))}
        </select>
        <button className={`btn-icon ${filter.favorites ? 'on' : ''}`} aria-pressed={filter.favorites}
          onClick={() => set({ favorites: !filter.favorites })}>
          <Star size={15} aria-hidden fill={filter.favorites ? 'currentColor' : 'none'} />
          Favoritas
        </button>
      </div>
      <div className="tb-cats" role="group" aria-label="Categoría">
        {[{ id: 'all' as const, label: 'Todas' }, ...CATEGORIES].map((c) => (
          <button key={c.id} className={`cat-chip ${filter.category === c.id ? 'on' : ''}`} aria-pressed={filter.category === c.id}
            onClick={() => set({ category: c.id })}>
            {c.label}
          </button>
        ))}
      </div>
      {shown.length === 0 ? (
        <div className="lp-empty">
          <p className="muted">Ninguna herramienta coincide con estos filtros.</p>
          <button onClick={() => setFilter(NO_FILTER)}>Quitar los filtros</button>
        </div>
      ) : (
        <ul className="tool-grid">
          {shown.map((t) => (
            <ToolCard key={t.id} tool={t} availability={availability} favorite={favorites.has(t.id)} onToggleFavorite={() => toggleFav(t.id)}
              onOpen={() => onOpen(t)} onInfo={() => onInfo(t)} />
          ))}
        </ul>
      )}
    </div>
  )
}
