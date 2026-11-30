// Biblioteca de recursos (R3-2): tarjetas de textos, stickers, efectos, transiciones, filtros y
// animaciones, con búsqueda, vista previa al pasar el ratón, botón «Añadir» y arrastrar a la línea de tiempo o a un clip.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Blend, Clapperboard, Palette, Plus, Search, Sparkles, Sticker, Type, type LucideIcon } from 'lucide-react'
import { api, bridge } from '../../api/client'
import type { ColorPreset } from '../../api/types'
import { useEditor, usePlayerSnapshot } from '../editor/EditorContext'
import { usePlugins } from '../graphics/GraphicsPanel'
import { snapFrame } from '../timeline/math'
import {
  animationKeyframes, buildResources, RESOURCE_LABELS, RESOURCE_MIME, searchResources,
  type AnimationPreset, type Resource, type ResourceTab,
} from './resources'
import { useApplyResource } from './useApplyResource'

const ICONS: Partial<Record<ResourceTab, LucideIcon>> = {
  text: Type, stickers: Sticker, effects: Sparkles, transitions: Blend, filters: Palette, animations: Clapperboard,
}
const HINTS: Partial<Record<ResourceTab, string>> = {
  text: 'Pulsa + para añadirlo en el cabezal o arrástralo a la línea de tiempo.',
  stickers: 'Pulsa + para añadirlo en el cabezal o arrástralo a la línea de tiempo.',
  effects: 'Se aplica a los clips seleccionados, o suéltalo sobre un clip.',
  transitions: 'Entra al principio del clip: debe tener otro clip pegado delante.',
  filters: 'Sustituye el color de los clips seleccionados, o suéltalo sobre un clip.',
  animations: 'Entrada, salida o bucle en los clips de vídeo o imagen seleccionados, o suéltala sobre un clip.',
}

function cardUrl(pluginId: string): string {
  const b = bridge()
  const q = b.token ? `?token=${encodeURIComponent(b.token)}` : ''
  return `${b.apiBase}/api/plugins/${encodeURIComponent(pluginId)}/card${q}`
}

/** Presets de color y de animación (se leen una vez por sesión de la biblioteca). */
function usePresets(): { colors: ColorPreset[]; animations: AnimationPreset[]; failed: boolean } {
  const [state, setState] = useState<{ colors: ColorPreset[]; animations: AnimationPreset[]; failed: boolean }>({ colors: [], animations: [], failed: false })
  useEffect(() => {
    let alive = true
    Promise.all([
      api<{ presets: ColorPreset[] }>('/api/color/presets'),
      api<{ presets: AnimationPreset[] }>('/api/animations/presets'),
    ])
      .then(([c, a]) => alive && setState({ colors: c.presets, animations: a.presets, failed: false }))
      .catch(() => alive && setState((s) => ({ ...s, failed: true })))
    return () => {
      alive = false
    }
  }, [])
  return state
}

export function ResourceLibrary({ tab, children }: { tab: ResourceTab; children?: React.ReactNode }) {
  const ed = useEditor()
  const plugins = usePlugins()
  const presets = usePresets()
  const time = usePlayerSnapshot(ed.player).time
  const apply = useApplyResource()
  const [query, setQuery] = useState('')
  const all = useMemo(() => buildResources(plugins, presets.colors, presets.animations, cardUrl), [plugins, presets])
  const items = useMemo(() => searchResources(all[tab], query), [all, tab, query])
  const add = (r: Resource) => void apply(r, { time: snapFrame(time, ed.rate), clipIds: [...ed.selection] })
  const Icon = ICONS[tab] ?? Sparkles

  return (
    <section className="side-panel resources" aria-label={RESOURCE_LABELS[tab]}>
      <label className="res-search">
        <Search size={14} aria-hidden />
        <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={`Buscar en ${RESOURCE_LABELS[tab].toLowerCase()}`}
          aria-label={`Buscar en ${RESOURCE_LABELS[tab].toLowerCase()}`} />
      </label>
      <p className="muted small">{HINTS[tab]}</p>
      {presets.failed && <p className="warn small">No se pudieron leer los filtros ni las animaciones.</p>}
      {items.length === 0 ? (
        <p className="muted small">{query ? 'Nada coincide con la búsqueda.' : 'Cargando…'}</p>
      ) : (
        <ul className="res-grid">
          {items.map((r) => (
            <ResourceCard key={r.key} resource={r} icon={Icon} onAdd={() => add(r)} />
          ))}
        </ul>
      )}
      {children}
    </section>
  )
}

const reducedMotion = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches

function ResourceCard({ resource: r, icon: Icon, onAdd }: { resource: Resource; icon: LucideIcon; onAdd: () => void }) {
  const [hover, setHover] = useState(false)
  const [broken, setBroken] = useState(false)
  const demo = useRef<HTMLSpanElement>(null)
  // Animaciones: el cuadrado de la tarjeta repite el movimiento mientras el ratón está encima.
  useEffect(() => {
    const el = demo.current
    if (!hover || !el || !r.animation || reducedMotion() || typeof el.animate !== 'function') return
    const anim = el.animate(animationKeyframes(r.animation), {
      duration: r.animation.default_duration * 1000, iterations: Infinity, endDelay: r.slot === 'loop' ? 0 : 400, fill: 'both',
    })
    return () => anim.cancel()
  }, [hover, r])
  const swatch = r.color ? swatchStyle(r.color as Record<string, unknown>) : undefined
  return (
    <li
      className="res-card"
      draggable
      title={r.description || r.name}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      onFocus={() => setHover(true)}
      onBlur={() => setHover(false)}
      onDragStart={(e) => {
        e.dataTransfer.setData(RESOURCE_MIME, JSON.stringify(r))
        e.dataTransfer.effectAllowed = 'copy'
      }}
    >
      <div className="res-thumb" style={swatch} aria-hidden>
        {r.card && hover && !broken ? (
          <img src={r.card} alt="" onError={() => setBroken(true)} />
        ) : r.animation ? (
          <span ref={demo} className="res-demo" />
        ) : r.color ? null : (
          <Icon size={22} />
        )}
      </div>
      <span className="res-name">{r.name}</span>
      {r.badge && <span className="res-badge">{r.badge}</span>}
      <button className="res-add" onClick={onAdd} aria-label={`Añadir «${r.name}»`} title="Añadir">
        <Plus size={14} aria-hidden />
      </button>
    </li>
  )
}

/** Muestra de un filtro: un degradado neutro teñido por los valores principales del preset (orientativo, no exacto). */
function swatchStyle(color: Record<string, unknown>): React.CSSProperties {
  const n = (k: string) => (typeof color[k] === 'number' ? (color[k] as number) : 0)
  const warm = Math.max(-1, Math.min(1, n('temperature') / 50))
  const sat = 1 + Math.max(-1, Math.min(1, n('saturation') / 100))
  const light = 1 + Math.max(-0.5, Math.min(0.5, n('exposure') / 4))
  return { background: 'linear-gradient(135deg, #3a6ea5, #d9a066 55%, #6bb36b)',
    filter: `sepia(${Math.max(0, warm) * 0.6}) hue-rotate(${Math.min(0, warm) * 30}deg) saturate(${sat}) brightness(${light})` }
}
