import { useMemo } from 'react'
import { ArrowDown, ArrowUp, X } from 'lucide-react'
import type { Clip, PluginInfo } from '../../api/types'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'
import { useProject } from '../../state/project'
import { useEditor } from '../editor/EditorContext'
import { previousAbutting } from '../graphics/helpers'
import { usePlugins } from '../graphics/GraphicsPanel'
import { NumberField } from '../inspector/Fields'
import { SchemaForm } from '../plugins/SchemaForm'
import { MaskSection } from './MaskSection'
import { frameLength } from '../timeline/math'

interface EffectItem {
  plugin: string
  params?: Record<string, unknown>
  enabled?: boolean
}

/** Efectos, máscara, zoom y transición del clip de imagen seleccionado. */
export function EffectsPanel() {
  const ed = useEditor()
  const plugins = usePlugins()
  const selected = ed.tracks.flatMap((t) => t.clips.filter((c) => ed.selection.has(c.id)).map((c) => ({ clip: c, track: t })))
  const item = selected.length === 1 ? selected[0] : null
  const media = item ? ed.mediaById.get(item.clip.media_id ?? '') : undefined
  if (!item || !media || media.kind === 'audio') {
    return (
      <section className="side-panel effects">
        <div className="panel-head">
          <h2>Efectos</h2>
        </div>
        <p className="muted small">
          Selecciona un clip de video o imagen para añadirle efectos, una máscara, zoom o una transición con el clip anterior.
        </p>
      </section>
    )
  }
  return (
    <section className="side-panel effects">
      <div className="panel-head">
        <h2>Efectos</h2>
        {item.track.locked && <span className="chip warn">Pista bloqueada</span>}
      </div>
      <ZoomSection clip={item.clip} locked={item.track.locked ?? false} />
      <EffectList clip={item.clip} plugins={plugins} locked={item.track.locked ?? false} />
      <MaskSection clip={item.clip} locked={item.track.locked ?? false} />
      <TransitionSection clip={item.clip} plugins={plugins} locked={item.track.locked ?? false} />
    </section>
  )
}

function ZoomSection({ clip, locked }: { clip: Clip; locked: boolean }) {
  const { edit } = useProject()
  const params = (clip.params ?? {}) as Record<string, unknown>
  const num = (k: string, d: number) => (typeof params[k] === 'number' ? (params[k] as number) : d)
  const set = (patch: Record<string, number | null>) => void edit({ op: 'clip.update', clip_ids: [clip.id], params: patch })
  const animated = !!(clip.automation as Record<string, unknown> | undefined)?.zoom
  const kenBurns = async () => {
    await edit({ op: 'clip.automation.set', clip_id: clip.id, param: 'zoom', points: [{ t: 0, v: 1, ease: 'ease_in_out' }, { t: clip.duration, v: 1.3 }] })
    await edit({ op: 'clip.automation.set', clip_id: clip.id, param: 'focus_x', points: [{ t: 0, v: 0.4, ease: 'ease_in_out' }, { t: clip.duration, v: 0.6 }] })
  }
  return (
    <>
      <h3>Zoom</h3>
      <NumberField label="Zoom" unit="%" min={100} max={1000} step={1} value={Math.round(num('zoom', 1) * 100)} disabled={locked || animated}
        isDefault={!('zoom' in params)} onCommit={(v) => set({ zoom: v / 100 })} onReset={() => set({ zoom: null })} />
      <NumberField label="Foco horizontal" unit="%" min={0} max={100} step={1} value={Math.round(num('focus_x', 0.5) * 100)} disabled={locked}
        isDefault={!('focus_x' in params)} onCommit={(v) => set({ focus_x: v / 100 })} onReset={() => set({ focus_x: null })} />
      <NumberField label="Foco vertical" unit="%" min={0} max={100} step={1} value={Math.round(num('focus_y', 0.5) * 100)} disabled={locked}
        isDefault={!('focus_y' in params)} onCommit={(v) => set({ focus_y: v / 100 })} onReset={() => set({ focus_y: null })} />
      <div className="row">
        <button disabled={locked} onClick={() => void kenBurns()} title="Acercamiento lento del 100 % al 130 % durante todo el clip, con un pequeño paneo">
          Zoom lento (Ken Burns)
        </button>
      </div>
      <p className="muted small">
        Amplía el cuadro y recorta una ventana centrada en el foco. Para animarlo, añade keyframes de «Zoom» y «Foco» en la pestaña Propiedades.
        {animated && ' Este clip tiene el zoom animado: el valor fijo no se usa.'}
      </p>
    </>
  )
}

function EffectList({ clip, plugins, locked }: { clip: Clip; plugins: PluginInfo[]; locked: boolean }) {
  const { edit } = useProject()
  const effects = useMemo(() => ((clip.params as Record<string, unknown> | undefined)?.effects as EffectItem[] | undefined) ?? [], [clip.params])
  const available = plugins.filter((p) => p.type === 'effect' && p.status === 'loaded')
  const save = (next: EffectItem[]) => void edit({ op: 'clip.update', clip_ids: [clip.id], params: { effects: next.length ? next : null } })
  const move = (i: number, d: number) => {
    const next = [...effects]
    const j = i + d
    if (j < 0 || j >= next.length) return
    ;[next[i], next[j]] = [next[j], next[i]]
    save(next)
  }
  return (
    <>
      <h3>Efectos</h3>
      <select
        value=""
        disabled={locked || effects.length >= 8}
        aria-label="Añadir efecto"
        onChange={(e) => e.target.value && save([...effects, { plugin: e.target.value }])}
      >
        <option value="">+ Añadir efecto…</option>
        {available.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
            {p.preview === 'approximate' ? ' (vista previa aproximada)' : p.preview === 'none' ? ' (solo al exportar)' : ''}
          </option>
        ))}
      </select>
      {effects.length === 0 && <p className="muted small">Sin efectos. Se aplican en orden, de arriba abajo, después del color.</p>}
      <ol className="effect-list">
        {effects.map((e, i) => {
          const info = plugins.find((p) => p.id === e.plugin)
          return (
            <li key={`${e.plugin}-${i}`}>
              <div className="row">
                <label className="check">
                  <input type="checkbox" checked={e.enabled !== false} disabled={locked}
                    onChange={(ev) => save(effects.map((x, j) => (j === i ? { ...x, enabled: ev.target.checked } : x)))} />
                  <strong>{info?.name ?? e.plugin}</strong>
                </label>
                <span className="spacer" />
                <button className="link" disabled={locked || i === 0} onClick={() => move(i, -1)} aria-label="Subir" title="Subir">
                  <ArrowUp size={14} aria-hidden />
                </button>
                <button className="link" disabled={locked || i === effects.length - 1} onClick={() => move(i, 1)} aria-label="Bajar" title="Bajar">
                  <ArrowDown size={14} aria-hidden />
                </button>
                <button className="link" disabled={locked} onClick={() => save(effects.filter((_, j) => j !== i))} aria-label="Quitar efecto"
                  title="Quitar efecto">
                  <X size={14} aria-hidden />
                </button>
              </div>
              {info?.alpha && <p className="muted small">Deja transparencia: lo de abajo se ve a través.</p>}
              {info?.preview === 'approximate' && <p className="muted small">La vista previa es una aproximación; la exportación usa el filtro exacto.</p>}
              {info?.preview === 'none' && (
                <p className="muted small">No se ve en la vista previa (compara varios fotogramas): se aplica al exportar. Compruébalo con «📷 Fotograma» o exportando un tramo.</p>
              )}
              <SchemaForm
                schema={info?.config_schema}
                values={(e.params ?? {}) as Record<string, unknown>}
                disabled={locked}
                onCommit={(patch) => {
                  const params: Record<string, unknown> = { ...(e.params ?? {}) }
                  for (const [k, v] of Object.entries(patch)) {
                    if (v === null) delete params[k]
                    else params[k] = v
                  }
                  save(effects.map((x, j) => (j === i ? { ...x, params } : x)))
                }}
              />
            </li>
          )
        })}
      </ol>
    </>
  )
}

function TransitionSection({ clip, plugins, locked }: { clip: Clip; plugins: PluginInfo[]; locked: boolean }) {
  const { edit } = useProject()
  const ed = useEditor()
  const prev = previousAbutting(ed.tracks, clip)
  const trs = plugins.filter((p) => p.type === 'transition' && p.status === 'loaded')
  const current = clip.transition ?? null
  const frame = frameLength(ed.rate)
  return (
    <>
      <h3>Transición con el clip anterior</h3>
      {!prev ? (
        <p className="muted small">Una transición une este clip con el anterior de su pista: deben estar pegados, sin hueco.</p>
      ) : (
        <>
          <label className="select-field">
            Tipo
            <select
              value={current?.plugin ?? 'none'}
              disabled={locked}
              onChange={(e) =>
                e.target.value === 'none'
                  ? void edit({ op: 'transition.remove', clip_id: clip.id })
                  : void edit({ op: 'transition.set', clip_id: clip.id, plugin: e.target.value, duration: current?.duration ?? Math.round((0.5 * F) / frame) * frame })
              }
            >
              <option value="none">Sin transición (corte)</option>
              {trs.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                  {p.preview === 'approximate' ? ' (vista previa aproximada)' : ''}
                </option>
              ))}
            </select>
          </label>
          {current && (
            <NumberField label="Duración" unit="s" min={0.1} max={5} step={0.05} value={Math.round((current.duration / F) * 100) / 100} disabled={locked}
              onCommit={(v) => void edit({ op: 'transition.set', clip_id: clip.id, plugin: current.plugin, duration: Math.round((v * F) / frame) * frame, params: current.params ?? {} })} />
          )}
          <p className="muted small">
            La transición ocupa media duración a cada lado del corte, con material de los dos clips más allá de sus bordes (el montaje no se acorta). No
            se combina con fundidos, máscara, opacidad, posición ni zoom animado en esos clips.
          </p>
        </>
      )}
    </>
  )
}
