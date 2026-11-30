import { useEffect, useRef, useState } from 'react'
import type { CaptionCue } from '../../api/types'
import { subtitleBox, movedPosition, type SubtitleBox } from '../../render/subtitleBox'
import { ContextMenu, type MenuEntry } from '../../shared/ContextMenu'
import { useProject } from '../../state/project'
import { useEditor, usePlayerSnapshot } from '../editor/EditorContext'
import { layerMove, nextInStack, sameSpot, stackTarget, type AltSpot } from './layerMath'

type Drag =
  // `cycle`: con Alt, el gráfico que se elige si se suelta sin arrastrar (el siguiente de la pila bajo el puntero).
  | { kind: 'graphic'; id: string; x0: number; y0: number; sx: number; sy: number; dx: number; dy: number; cycle?: string; spot?: AltSpot }
  | { kind: 'subtitle'; cue: CaptionCue; box: SubtitleBox; sx: number; sy: number; dx: number; dy: number }

interface Rect {
  left: number
  top: number
  width: number
  height: number
}

const MIN_MOVE_PX = 3

/** Capa sobre el visor: clic en un gráfico o en el subtítulo para seleccionarlo y arrastrarlo a otro sitio. Al soltar se
 * guarda en un solo paso que se deshace con Ctrl+Z: la posición del clip de gráficos (x, y) o la posición libre de los
 * subtítulos (es un estilo del proyecto: se mueven todos).
 * Gráficos superpuestos (etapa 7 original, C3): Alt+clic elige el de debajo (cada Alt+clic en el mismo punto baja uno),
 * Alt+arrastrar mueve el elegido, y el clic derecho abre «Elementos aquí» y «Traer adelante / Enviar atrás» (sube o baja
 * su pista una posición visible: es la regla de capas, la misma de la exportación). */
export function MoveLayer({ width, height, subtitleCanvas }: { width: number; height: number; subtitleCanvas: () => HTMLCanvasElement | null }) {
  const ed = useEditor()
  const { edit, setError, project } = useProject()
  const snapshot = usePlayerSnapshot(ed.player)
  const layer = useRef<HTMLDivElement>(null)
  const [drag, setDrag] = useState<Drag | null>(null)
  const [hover, setHover] = useState<'graphic' | 'subtitle' | null>(null)
  const [outline, setOutline] = useState<Rect | null>(null)
  const [menu, setMenu] = useState<{ x: number; y: number; items: MenuEntry[] } | null>(null)
  /** Dónde fue el último Alt+clic: si cambia el punto, el instante o el proyecto, el recorrido empieza de nuevo. */
  const lastAlt = useRef<AltSpot | null>(null)

  const clips = ed.tracks.flatMap((track) => track.clips.map((clip) => ({ clip, track })))
  const t = snapshot.time
  const cue = ed.showSubtitles ? ed.captions?.cues.find((c) => c.start <= t && t < c.end) ?? null : null
  const style = ed.captions?.style
  const selectedGraphic = clips.find(({ clip, track }) => track.kind === 'graphics' && ed.selection.has(clip.id) && clip.timeline_start <= t && t < clip.timeline_start + clip.duration)
  const scale = () => (layer.current ? layer.current.getBoundingClientRect().width / width : 1)
  const prefix = (c: CaptionCue) => (style?.speaker_names && c.speaker ? `${c.speaker}: ` : '')
  const boxOf = (c: CaptionCue) => (style ? subtitleBox(style, prefix(c) + c.text, width, height) : null)

  // Marco del gráfico seleccionado (lo que tiene dibujado), con el reproductor parado: mide sus píxeles.
  useEffect(() => {
    if (!selectedGraphic || snapshot.playing || !ed.player || !layer.current) return setOutline(null)
    const id = window.setTimeout(() => {
      const b = ed.player?.sceneBounds(selectedGraphic.clip.id)
      const r = layer.current?.getBoundingClientRect()
      setOutline(b && r ? { left: b.left - r.left, top: b.top - r.top, width: b.width, height: b.height } : null)
    }, 60)
    return () => window.clearTimeout(id)
  }, [selectedGraphic?.clip.id, selectedGraphic?.clip, snapshot.playing, t, ed.player, project?.version])

  const hitSubtitle = (clientX: number, clientY: number) => {
    const box = cue && boxOf(cue)
    const r = layer.current?.getBoundingClientRect()
    if (!box || !r) return null
    const s = r.width / width
    const pad = 6
    const x = clientX - r.left, y = clientY - r.top
    return x >= box.x * s - pad && x <= (box.x + box.w) * s + pad && y >= box.y * s - pad && y <= (box.y + box.h) * s + pad ? box : null
  }

  const translate = (d: Drag | null) => {
    if (!d) return
    const dx = d.dx, dy = d.dy
    if (d.kind === 'graphic') ed.player?.nudge(d.id, dx, dy)
    else {
      const c = subtitleCanvas()
      if (c) c.style.translate = dx || dy ? `${dx}px ${dy}px` : ''
    }
  }

  const finish = async (d: Drag, commit: boolean) => {
    setDrag(null)
    const moved = Math.hypot(d.dx, d.dy) >= MIN_MOVE_PX
    const reset = () => translate({ ...d, dx: 0, dy: 0 })
    if (!commit || !moved) {
      reset()
      if (d.kind === 'subtitle' && !moved && commit) ed.actions.selectCue(d.cue.id, false)
      if (d.kind === 'graphic' && d.cycle && !moved && commit) {
        selectGraphic(d.cycle)
        lastAlt.current = d.spot ?? null
      }
      return
    }
    const r = layer.current!.getBoundingClientRect()
    try {
      if (d.kind === 'graphic') {
        const round = (v: number) => Math.round(v * 10000) / 10000
        await edit({ op: 'clip.update', clip_ids: [d.id], params: { x: round(d.x0 + d.dx / r.width), y: round(d.y0 + d.dy / r.height) } })
      } else {
        const s = r.width / width
        await edit({ op: 'caption.style', style: { position: 'custom', ...movedPosition(d.box, d.dx / s, d.dy / s, width, height) } })
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      // El cambio ya está en el proyecto: se quita el desplazamiento provisional cuando el visor lo ha redibujado.
      window.setTimeout(reset, d.kind === 'subtitle' ? 350 : 60)
    }
  }

  useEffect(() => {
    if (!drag) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') void finish(drag, false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  const byId = (id: string) => clips.find(({ clip }) => clip.id === id)
  /** Gráficos bajo el puntero, de arriba abajo (solo los que son clips del proyecto). */
  const graphicsAt = (clientX: number, clientY: number) => (ed.player?.scenesAt(clientX, clientY) ?? []).filter((id) => byId(id))
  const isSelected = (id: string) => ed.selection.has(id)
  const selectGraphic = (id: string) => {
    ed.setSelection(new Set([id]))
    ed.setSelectedTrackId(null)
  }
  /** Se puede arrastrar si su pista no está bloqueada y su posición no está animada (como con el clic normal). */
  const draggable = (id: string) => {
    const found = byId(id)
    const auto = found?.clip.automation ?? {}
    return !!found && !found.track.locked && !(auto.x?.length ?? 0) && !(auto.y?.length ?? 0)
  }

  // Alt+clic: elige el gráfico siguiente de la pila bajo el puntero. Alt+arrastrar: mueve el elegido (o el de arriba).
  const onAltDown = (e: React.PointerEvent<HTMLDivElement>, stack: string[]) => {
    e.preventDefault()
    const spot: AltSpot = { x: e.clientX, y: e.clientY, time: t, version: project?.version ?? 0 }
    const cycle = nextInStack(stack, isSelected, sameSpot(lastAlt.current, spot))!
    const target = stackTarget(stack, isSelected)!
    if (!draggable(target)) {
      selectGraphic(cycle)
      lastAlt.current = spot
      return
    }
    const p = (byId(target)!.clip.params ?? {}) as { x?: number; y?: number }
    e.currentTarget.setPointerCapture(e.pointerId)
    setDrag({ kind: 'graphic', id: target, x0: p.x ?? 0, y0: p.y ?? 0, sx: e.clientX, sy: e.clientY, dx: 0, dy: 0, cycle, spot })
  }

  const reorder = async (id: string, dir: 'front' | 'back') => {
    const found = byId(id)
    if (!found) return
    const move = layerMove(ed.tracks, found.track.id, dir)
    if (!move.ok) {
      if (move.reason === 'locked') {
        setError(`La pista «${move.trackName ?? ''}» está bloqueada: desbloquéala en la línea de tiempo para cambiar el orden de las capas.`)
      } else if (move.reason === 'matte') {
        setError(
          `La pista «${move.trackName ?? ''}» usa la pista de encima como máscara y este cambio las separaría. Para no romper la máscara, este orden no se cambia desde el visor.`,
        )
      }
      return
    }
    try {
      await edit({ op: 'track.move', track_id: found.track.id, index: move.index })
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  const onContextMenu = (e: React.MouseEvent<HTMLDivElement>) => {
    if (drag || !ed.player) return
    const stack = graphicsAt(e.clientX, e.clientY)
    if (!stack.length) return
    e.preventDefault()
    const target = stackTarget(stack, isSelected)!
    selectGraphic(target) // como en la línea de tiempo: el clic derecho elige aquello sobre lo que actúa
    const track = byId(target)!.track
    const front = layerMove(ed.tracks, track.id, 'front')
    const back = layerMove(ed.tracks, track.id, 'back')
    const label = (id: string, i: number) => {
      const f = byId(id)!
      return `${i + 1}. ${f.clip.name || 'Gráfico'} · ${f.track.name ?? 'pista'}${f.track.locked ? ' (bloqueada)' : ''}`
    }
    setMenu({
      x: e.clientX,
      y: e.clientY,
      items: [
        {
          label: `Elementos aquí (${stack.length})`,
          items: stack.map((id, i) => ({ label: label(id, i), checked: id === target, onSelect: () => selectGraphic(id) })),
        },
        'separator',
        { label: 'Traer adelante', disabled: !front.ok && front.reason === 'edge', onSelect: () => void reorder(target, 'front') },
        { label: 'Enviar atrás', disabled: !back.ok && back.reason === 'edge', onSelect: () => void reorder(target, 'back') },
      ],
    })
  }

  const onPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || !ed.player) return
    // Con Alt y gráficos bajo el puntero, se recorren; sin gráficos, Alt no cambia nada (el subtítulo se elige y se
    // arrastra como siempre).
    if (e.altKey) {
      const stack = graphicsAt(e.clientX, e.clientY)
      if (stack.length) return onAltDown(e, stack)
    }
    const box = hitSubtitle(e.clientX, e.clientY)
    if (box && cue) {
      e.preventDefault()
      e.currentTarget.setPointerCapture(e.pointerId)
      setDrag({ kind: 'subtitle', cue, box, sx: e.clientX, sy: e.clientY, dx: 0, dy: 0 })
      return
    }
    const id = ed.player.sceneAt(e.clientX, e.clientY)
    const found = id ? clips.find(({ clip }) => clip.id === id) : undefined
    if (!found) return
    ed.setSelection(new Set([found.clip.id]))
    ed.setSelectedTrackId(null)
    if (found.track.locked) return
    const auto = found.clip.automation ?? {}
    if ((auto.x?.length ?? 0) > 0 || (auto.y?.length ?? 0) > 0) {
      setError('La posición de este gráfico está animada con keyframes: muévela desde sus keyframes (inspector).')
      return
    }
    const p = (found.clip.params ?? {}) as { x?: number; y?: number }
    e.preventDefault()
    e.currentTarget.setPointerCapture(e.pointerId)
    setDrag({ kind: 'graphic', id: found.clip.id, x0: p.x ?? 0, y0: p.y ?? 0, sx: e.clientX, sy: e.clientY, dx: 0, dy: 0 })
  }

  const onPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (drag) {
      const next = { ...drag, dx: e.clientX - drag.sx, dy: e.clientY - drag.sy }
      // Alt+arrastrar: el gráfico que se mueve pasa a ser el elegido (así su marco lo acompaña).
      if (next.kind === 'graphic' && next.cycle && !isSelected(next.id) && Math.hypot(next.dx, next.dy) >= MIN_MOVE_PX) selectGraphic(next.id)
      setDrag(next)
      translate(next)
      return
    }
    if (!ed.player) return
    setHover(hitSubtitle(e.clientX, e.clientY) ? 'subtitle' : ed.player.sceneAt(e.clientX, e.clientY) ? 'graphic' : null)
  }

  const s = scale()
  const subBox = cue && (hover === 'subtitle' || drag?.kind === 'subtitle') ? boxOf(cue) : null
  return (
    <>
    <div
      ref={layer}
      className={`move-layer ${hover || drag ? 'can-move' : ''} ${drag ? 'dragging' : ''}`}
      data-testid="move-layer"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={() => drag && void finish(drag, true)}
      onPointerCancel={() => drag && void finish(drag, false)}
      onPointerLeave={() => !drag && setHover(null)}
      onContextMenu={onContextMenu}
      title={
        hover === 'subtitle'
          ? 'Arrastra para mover los subtítulos'
          : hover === 'graphic'
            ? 'Arrastra para mover el gráfico · Alt+clic: el de debajo · clic derecho: elementos aquí y orden de capas'
            : undefined
      }
    >
      {outline && !(drag?.kind === 'subtitle') && (
        <div
          className="move-outline"
          style={{ left: outline.left + (drag?.kind === 'graphic' ? drag.dx : 0), top: outline.top + (drag?.kind === 'graphic' ? drag.dy : 0), width: outline.width, height: outline.height }}
        />
      )}
      {subBox && (
        <div
          className="move-outline subtitle"
          style={{ left: subBox.x * s + (drag?.dx ?? 0), top: subBox.y * s + (drag?.dy ?? 0), width: subBox.w * s, height: subBox.h * s }}
        />
      )}
    </div>
    {/* Fuera de la capa: aunque se dibuja en <body>, en React sus eventos suben por el árbol de componentes, y un clic en
        el menú encima del visor llegaba a la capa como un clic en un gráfico. */}
    {menu && <ContextMenu x={menu.x} y={menu.y} items={menu.items} onClose={() => setMenu(null)} />}
    </>
  )
}
