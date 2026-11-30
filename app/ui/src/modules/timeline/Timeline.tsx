import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Captions } from 'lucide-react'
import type { Clip, Track } from '../../api/types'
import { issuesByCue, worstSeverity } from '../captions/helpers'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'
import { useProject } from '../../state/project'
import { MARKER_COLORS, MEDIA_MIME, SOUND_TRACKS, useEditor, usePlayerSnapshot } from '../editor/EditorContext'
import { ContextMenu, type MenuEntry } from '../../shared/ContextMenu'
import { ClipView } from './ClipView'
import { clipMenu, laneMenu, liveActions } from './clipMenu'
import { latestPerFrame } from './latestPerFrame'
import { TimelineToolbar } from './TimelineToolbar'
import { CommentLane } from './CommentLane'
import { COMMENT_LANE_FOLDED_H, COMMENT_LANE_H } from './commentLaneMath'
import {
  canPlace, clampTrim, clipEnd, companionIds, fitZoom, flicksToPx, groupIds, neighbours, pxToFlicks, rulerTicks, type Tick,
  autoScrollStep, boxHit, rangeSelect, rulerWindow, snapFrame, visibleClips, visibleCues,
  snapMove, snapTargets, snapTime, timelineEnd,
} from './math'
import { TrackHeader } from './TrackHeader'
import { clipAt, RESOURCE_MIME } from '../library/resources'
import { draggedResource, useApplyResource } from '../library/useApplyResource'

export const HEADER_W = 172
export const TRACK_H = 58
export const RULER_H = 28
const SNAP_PX = 8
const MIN_ZOOM = 4
const MAX_ZOOM = 400

// Un vídeo en una pista de audio es su sonido separado: puede ir a otra pista de sonido, pero no a una de imagen.
const ACCEPTS: Record<string, string[]> = { video: ['video', 'image'], audio: ['audio', 'video'], music: ['audio', 'video'], voice: ['audio', 'video'] }
const trackClass = (kind: string) => (SOUND_TRACKS.includes(kind) ? 'sound' : kind)
/** Un clip de gráficos solo cabe en pistas de gráficos y al revés; un clip no cambia entre pistas de imagen y de sonido. */
const fitsTrack = (clip: Clip, own: Track, target: Track, kind: string | undefined): boolean =>
  clip.scene
    ? target.kind === 'graphics'
    : !!kind && !!ACCEPTS[target.kind]?.includes(kind) && trackClass(own.kind) === trackClass(target.kind)

type Drag =
  | { kind: 'move'; ids: string[]; linked: string[]; dt: number; dest: string | null; valid: boolean }
  | { kind: 'trim'; id: string; edge: 'start' | 'end'; time: number }

export function Timeline() {
  const { edit, fullDocument, scope, leaveSequence } = useProject()
  /** Duración de la secuencia de un clip compuesto (lo más que se puede alargar). */
  const sequenceEnd = (id: string) =>
    Math.max(0, ...(fullDocument?.sequences?.find((s) => s.id === id)?.tracks ?? []).flatMap((t) => t.clips.map((c) => c.timeline_start + c.duration)))
  const ed = useEditor()
  const applyResource = useApplyResource()
  const { tracks, mediaById, rate, zoom, setZoom, snap, selection, setSelection, selectedTrackId, setSelectedTrackId, player } = ed
  const scroller = useRef<HTMLDivElement>(null)
  // El menú llama a las acciones del último render (con la selección que hizo el propio clic derecho).
  const actionsRef = useRef(ed.actions)
  actionsRef.current = ed.actions
  const menuActions = useMemo(() => liveActions(() => actionsRef.current), [])
  const [viewport, setViewport] = useState(800)
  const [drag, setDrag] = useState<Drag | null>(null)
  /** Recuadro de selección (en px dentro de la zona de pistas, desde su esquina). */
  const [box, setBox] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null)
  // Desplazamiento horizontal, redondeado a 200 px: solo decide qué tramo de la regla se dibuja.
  const [scrollX, setScrollX] = useState(0)
  const scrollFrame = useMemo(() => latestPerFrame<number>((x) => setScrollX(Math.floor(x / 200) * 200)), [])
  const [menu, setMenu] = useState<{ x: number; y: number; items: MenuEntry[] } | null>(null)
  const [commentsOpen, setCommentsOpen] = useState(true)
  const commentH = commentsOpen ? COMMENT_LANE_H : COMMENT_LANE_FOLDED_H

  useEffect(() => {
    const el = scroller.current
    if (!el) return
    const ro = new ResizeObserver(() => setViewport(el.clientWidth))
    ro.observe(el)
    setViewport(el.clientWidth)
    return () => ro.disconnect()
  }, [])

  const end = timelineEnd(tracks)
  const selectedClips = tracks.flatMap((t) => t.clips.filter((c) => selection.has(c.id)).map((c) => ({ c, t })))
  const selectedVideo = selectedClips.some(({ t }) => t.kind === 'video')
  const selectedLinked = selectedClips.some(({ c }) => !!c.link)
  const selectedGrouped = selectedClips.some(({ c }) => !!c.group)
  const lanePx = Math.max(flicksToPx(end + 10 * F, zoom), viewport - HEADER_W)

  // ---- Conversión de coordenadas ----------------------------------------------------------------
  const xToTime = useCallback(
    (clientX: number): number => {
      const el = scroller.current!
      const rect = el.getBoundingClientRect()
      return Math.max(0, pxToFlicks(clientX - rect.left + el.scrollLeft - HEADER_W, zoom))
    },
    [zoom],
  )
  const trackAtY = useCallback(
    (clientY: number): Track | null => {
      const el = scroller.current!
      const rect = el.getBoundingClientRect()
      // Las pistas empiezan bajo la regla y la franja de comentarios.
      const row = Math.floor((clientY - rect.top + el.scrollTop - RULER_H - commentH) / TRACK_H)
      return row >= 0 && row < tracks.length ? tracks[row] : null
    },
    [tracks, commentH],
  )

  // Un comentario que se abre para editar (tecla C, menú) despliega la franja y queda a la vista.
  const editingAt = ed.commentEditor?.time
  useEffect(() => {
    if (editingAt === undefined) return
    setCommentsOpen(true)
    const el = scroller.current
    if (!el) return
    const x = flicksToPx(editingAt, zoom)
    if (x < el.scrollLeft || x > el.scrollLeft + el.clientWidth - HEADER_W - 320) el.scrollLeft = Math.max(0, x - 120)
  }, [editingAt, zoom])
  const playhead = () => player?.time ?? 0
  const threshold = snap ? pxToFlicks(SNAP_PX, zoom) : 0

  /** Como mucho un `setDrag` por fotograma (A9-P1). */
  const dragFrame = () => latestPerFrame<Drag | null>(setDrag)

  /** Último clip elegido con un clic: el ancla de Mayús+clic (etapa 6 original del plan A–H). */
  const anchor = useRef<string | null>(null)

  /** Punto de la pantalla → coordenadas del CONTENIDO desplazable (no cambian al desplazar la vista). */
  const toContent = (clientX: number, clientY: number) => {
    const el = scroller.current!
    const r = el.getBoundingClientRect()
    return { x: clientX - r.left + el.scrollLeft, y: clientY - r.top + el.scrollTop }
  }

  /** Durante un arrastre, desplaza la vista mientras el puntero esté junto a un borde de la zona de pistas (a la derecha
   *  de las cabeceras y bajo la regla y los comentarios) y llama a `onScrolled` para recalcular con el puntero quieto.
   *  Vertical solo si se pide (el recuadro). Devuelve la función que lo para. */
  const startAutoScroll = (pointer: () => { x: number; y: number }, vertical: boolean, onScrolled: () => void) => {
    const el = scroller.current!
    let raf = 0
    const tick = () => {
      const r = el.getBoundingClientRect()
      const p = pointer()
      const dx = autoScrollStep(p.x, r.left + HEADER_W, r.left + el.clientWidth)
      const dy = vertical ? autoScrollStep(p.y, r.top + RULER_H + commentH, r.top + el.clientHeight) : 0
      if (dx || dy) {
        const [bx, by] = [el.scrollLeft, el.scrollTop]
        el.scrollLeft += dx
        el.scrollTop += dy
        if (el.scrollLeft !== bx || el.scrollTop !== by) onScrolled()
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }

  // ---- Arrastrar clips ---------------------------------------------------------------------------
  const startMove = (e: React.PointerEvent, ids: string[], primary: Clip) => {
    const all = tracks.flatMap((t) => t.clips)
    const clips = ids.map((id) => all.find((c) => c.id === id)!).filter(Boolean)
    // Los clips vinculados y los del mismo grupo se mueven con los arrastrados (Alt: solo los arrastrados).
    const ignoreLink = e.altKey
    const companions = new Set(ignoreLink ? [] : companionIds(all, ids))
    const linked = all.filter((c) => companions.has(c.id) && !ids.includes(c.id))
    const idSet = new Set([...ids, ...linked.map((c) => c.id)])
    const startX = e.clientX
    const startY = e.clientY
    // El desplazamiento se mide en el CONTENIDO: si la vista se desplaza sola junto al borde, el clip sigue al puntero.
    const startContentX = toContent(startX, startY).x
    let pointer = { x: startX, y: startY }
    let stopAuto = () => {}
    let moved = false
    let last: Drag | null = null
    const frame = dragFrame()

    const compute = () => {
      const targets = snap ? snapTargets(tracks, idSet, playhead(), ed.markers) : []
      const dx = toContent(pointer.x, pointer.y).x - startContentX
      const dt = snapMove([...clips, ...linked], pxToFlicks(dx, zoom), targets, threshold, rate)
      const dest = ids.length === 1 ? (trackAtY(pointer.y)?.id ?? null) : null
      const valid = [...clips, ...linked].every((c) => {
        const own = tracks.find((t) => t.clips.some((x) => x.id === c.id))!
        const target = dest && ids.includes(c.id) ? tracks.find((t) => t.id === dest)! : own
        const kind = mediaById.get(c.media_id ?? '')?.kind
        return !target.locked && !own.locked && fitsTrack(c, own, target, kind) && canPlace(target, c.timeline_start + dt, c.duration, idSet)
      })
      last = { kind: 'move', ids, linked: linked.map((c) => c.id), dt, dest, valid }
      frame.push(last)
    }
    const onMove = (ev: PointerEvent) => {
      pointer = { x: ev.clientX, y: ev.clientY }
      if (!moved && Math.abs(ev.clientX - startX) < 3 && Math.abs(ev.clientY - startY) < 3) return
      if (!moved) stopAuto = startAutoScroll(() => pointer, false, compute) // solo horizontal al mover
      moved = true
      compute()
    }
    const onUp = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      stopAuto()
      frame.cancel()
      setDrag(null)
      if (!moved) {
        // Clic sin arrastrar sobre un clip de una selección múltiple: se queda solo con ese (y su grupo; Alt: solo él).
        if (ids.length > 1 && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
          setSelection(new Set(e.altKey ? [primary.id] : groupIds(all, primary)))
        }
        return
      }
      if (last?.kind !== 'move' || !last.valid) return
      const { dt, dest } = last
      const items = clips.map((c) => ({
        clip_id: c.id,
        start: c.timeline_start + dt,
        ...(dest ? { track_id: dest } : {}),
      }))
      const own = tracks.find((t) => t.clips.some((x) => x.id === primary.id))?.id
      if (dt !== 0 || (dest && dest !== own)) void edit({ op: 'clip.move', items, ...(ignoreLink ? { ignore_link: true } : {}) })
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

  const onClipPointerDown = (e: React.PointerEvent, clip: Clip, track: Track) => {
    if (e.button !== 0) return
    e.stopPropagation()
    const additive = e.ctrlKey || e.metaKey
    // Un clip agrupado se selecciona con todo su grupo (Alt: solo él).
    const members = e.altKey ? [clip.id] : groupIds(tracks.flatMap((t) => t.clips), clip)
    let next = new Set(selection)
    if (e.shiftKey) {
      // Mayús+clic: el rango continuo desde el último clip elegido (que sigue siendo el ancla); con Ctrl, se suma a la
      // selección. Sin ancla seleccionada, es como un clic (o Ctrl+clic) normal y este clip pasa a ser el ancla.
      const range = anchor.current && selection.has(anchor.current) ? rangeSelect(tracks, anchor.current, clip.id) : null
      if (range) next = new Set(additive ? [...selection, ...range] : range)
      else {
        next = new Set(additive ? [...selection, ...members] : members)
        anchor.current = clip.id
      }
    } else if (additive) {
      // Ctrl+clic: añade o quita ese clip (y su grupo), como siempre.
      if (next.has(clip.id)) members.forEach((id) => next.delete(id))
      else members.forEach((id) => next.add(id))
      anchor.current = clip.id
    } else {
      if (!next.has(clip.id)) next = new Set(members)
      else if (e.altKey) {
        // Alt sobre un clip agrupado ya seleccionado: solo él (el resto del grupo sale de la selección).
        groupIds(tracks.flatMap((t) => t.clips), clip).forEach((id) => id !== clip.id && next.delete(id))
      }
      anchor.current = clip.id
    }
    setSelection(next)
    setSelectedTrackId(null)
    if (additive || !next.has(clip.id) || track.locked) return
    const lockedIds = new Set(tracks.filter((t) => t.locked).flatMap((t) => t.clips.map((c) => c.id)))
    const ids = [...next].filter((id) => !lockedIds.has(id))
    startMove(e, ids, clip)
  }

  // ---- Clic derecho (menú contextual) ----------------------------------------------------------------
  const onClipContextMenu = (e: React.MouseEvent, clip: Clip) => {
    e.preventDefault()
    e.stopPropagation()
    const all = tracks.flatMap((t) => t.clips)
    // Sobre un clip que no estaba seleccionado, el menú actúa sobre él (y su grupo), como un clic.
    const ids = selection.has(clip.id) ? new Set(selection) : new Set(groupIds(all, clip))
    if (!selection.has(clip.id)) {
      setSelection(ids)
      setSelectedTrackId(null)
    }
    const chosen = tracks.flatMap((t) => t.clips.filter((c) => ids.has(c.id)).map((c) => ({ c, t })))
    const kindOf = (c: Clip) => mediaById.get(c.media_id ?? '')?.kind
    const sound = chosen.filter(({ c }) => {
      const m = mediaById.get(c.media_id ?? '')
      return !!m && (m.kind === 'audio' || (m.kind === 'video' && !!m.probe.audio))
    })
    const muted = sound.length > 0 && sound.every(({ c }) => c.params?.mute_audio === true)
    setMenu({
      x: e.clientX,
      y: e.clientY,
      items: clipMenu({
        actions: menuActions,
        selectionSize: ids.size,
        locked: chosen.some(({ t }) => t.locked),
        hasClipboard: ed.clipboard.length > 0,
        selectedLinked: chosen.some(({ c }) => !!c.link),
        selectedGrouped: chosen.some(({ c }) => !!c.group),
        hasVideoSelected: chosen.some(({ t }) => t.kind === 'video'),
        hasAudio: sound.length > 0,
        muted,
        setMuted: (m) =>
          void edit({ op: 'clip.update', clip_ids: sound.map(({ c }) => c.id), params: { mute_audio: m ? true : null } }),
        hasVisualMedia: chosen.some(({ c, t }) => !SOUND_TRACKS.includes(t.kind) && !c.scene && ['video', 'image'].includes(kindOf(c) ?? '')),
        speedable: chosen.length === 1 && (['video', 'audio'].includes(kindOf(chosen[0].c) ?? '') || !!chosen[0].c.sequence),
        snap,
        toggleSnap: () => ed.setSnap(!snap),
        openPasteAttributes: ed.openPasteAttributes,
        compoundId: clip.sequence ? clip.id : null,
      }),
    })
  }
  const onLaneContextMenu = (e: React.MouseEvent) => {
    if (e.target !== e.currentTarget) return
    e.preventDefault()
    setMenu({ x: e.clientX, y: e.clientY, items: laneMenu(menuActions, ed.clipboard.length > 0, snap, () => ed.setSnap(!snap)) })
  }

  // ---- Recortar ----------------------------------------------------------------------------------
  const onTrimDown = (e: React.PointerEvent, clip: Clip, track: Track, edge: 'start' | 'end') => {
    if (e.button !== 0) return
    e.stopPropagation()
    e.preventDefault()
    setSelection(new Set([clip.id]))
    setSelectedTrackId(null)
    const media = mediaById.get(clip.media_id ?? '')
    const { prevEnd, nextStart } = neighbours(track, clip)
    const mediaDuration = clip.sequence ? sequenceEnd(clip.sequence) : media?.kind === 'image' ? null : (media?.duration ?? null)
    const limits = { rate, mediaDuration, prevEnd, nextStart }
    const current = edge === 'start' ? clip.timeline_start : clipEnd(clip)
    let time = current
    const frame = dragFrame()

    const onMove = (ev: PointerEvent) => {
      const targets = snap ? snapTargets(tracks, new Set([clip.id]), playhead(), ed.markers) : []
      time = clampTrim(clip, edge, snapTime(xToTime(ev.clientX), targets, threshold), limits)
      frame.push({ kind: 'trim', id: clip.id, edge, time })
    }
    const onUp = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      frame.cancel()
      setDrag(null)
      if (time !== current) void edit({ op: 'clip.trim', clip_id: clip.id, edge, time })
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

  // Manejadores estables para los clips (A9-P1): `ClipView` va con `memo` y, si recibe funciones nuevas en cada render,
  // se redibujan todos los clips en cada movimiento del ratón (~27 ms por pista de 500 clips). Llaman a la versión del
  // último render, como el menú.
  const clipHandlers = useRef({ onClipPointerDown, onTrimDown, onClipContextMenu, openCompound: ed.actions.openCompound })
  clipHandlers.current = { onClipPointerDown, onTrimDown, onClipContextMenu, openCompound: ed.actions.openCompound }
  const stable = useMemo(
    () => ({
      onPointerDown: (e: React.PointerEvent, clip: Clip, track: Track) => clipHandlers.current.onClipPointerDown(e, clip, track),
      onTrimDown: (e: React.PointerEvent, clip: Clip, track: Track, edge: 'start' | 'end') =>
        clipHandlers.current.onTrimDown(e, clip, track, edge),
      onContextMenu: (e: React.MouseEvent, clip: Clip) => clipHandlers.current.onClipContextMenu(e, clip),
      onOpen: (clipId: string) => clipHandlers.current.openCompound(clipId),
    }),
    [],
  )

  // ---- Recuadro de selección: arrastrar desde un hueco de una pista selecciona lo que toca ---------------------------
  // El inicio se guarda en coordenadas del CONTENIDO: desplazar la vista (sola junto al borde, o con la rueda) no lo
  // mueve. Antes se recalculaba con el desplazamiento actual y el recuadro se deformaba (etapa 6 original, C2).
  const startBox = (e: React.PointerEvent, trackId: string) => {
    e.preventDefault() // sin seleccionar texto de la página al arrastrar
    const additive = e.ctrlKey || e.metaKey || e.shiftKey
    const before = new Set(selection)
    const sx = e.clientX
    const sy = e.clientY
    const start = toContent(sx, sy)
    const geom = { headerW: HEADER_W, top: RULER_H + commentH, rowH: TRACK_H }
    let pointer = { x: sx, y: sy }
    let stopAuto = () => {}
    let lastHit = ''
    const frame = latestPerFrame<{ x0: number; y0: number; x1: number; y1: number } | null>(setBox)
    let moved = false
    const update = () => {
      const now = toContent(pointer.x, pointer.y)
      frame.push({ x0: start.x, y0: start.y, x1: now.x, y1: now.y })
      const hit = boxHit(tracks, start, now, zoom, geom)
      const key = hit.join()
      if (key === lastHit) return // misma selección: no se vuelve a dibujar la línea de tiempo
      lastHit = key
      setSelection(new Set(additive ? [...before, ...hit] : hit))
    }
    const onMove = (ev: PointerEvent) => {
      pointer = { x: ev.clientX, y: ev.clientY }
      if (!moved && Math.abs(ev.clientX - sx) < 4 && Math.abs(ev.clientY - sy) < 4) return
      if (!moved) stopAuto = startAutoScroll(() => pointer, true, update) // horizontal y vertical
      moved = true
      update()
    }
    const onUp = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      stopAuto()
      frame.cancel()
      setBox(null)
      if (moved) {
        setSelectedTrackId(null)
        return
      }
      // Un clic sin arrastrar, como antes: nada seleccionado y la pista elegida.
      if (!additive) setSelection(new Set())
      setSelectedTrackId(trackId)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

  // ---- Cabezal (regla) ---------------------------------------------------------------------------
  const onRulerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return
    e.preventDefault()
    const seek = (clientX: number) => {
      const targets = snap ? snapTargets(tracks, new Set(), -1, ed.markers) : []
      ed.actions.seek(snapFrame(snapTime(xToTime(clientX), targets, threshold), rate))
    }
    seek(e.clientX)
    const onMove = (ev: PointerEvent) => seek(ev.clientX)
    const onUp = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

  // ---- Zoom con Ctrl + rueda, centrado en el puntero ---------------------------------------------
  useEffect(() => {
    const el = scroller.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey) return
      e.preventDefault()
      const rect = el.getBoundingClientRect()
      const anchorX = e.clientX - rect.left
      const timeAtCursor = (el.scrollLeft + anchorX - HEADER_W) / zoom
      const next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom * (e.deltaY < 0 ? 1.2 : 1 / 1.2)))
      setZoom(next)
      requestAnimationFrame(() => {
        el.scrollLeft = timeAtCursor * next + HEADER_W - anchorX
      })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [zoom, setZoom])

  // ---- Soltar medios de la biblioteca ------------------------------------------------------------
  const onDropOnLane = (e: React.DragEvent, track: Track | null) => {
    const time = snapFrame(xToTime(e.clientX), rate)
    const resource = draggedResource(e)
    if (resource) {
      // Recursos de la biblioteca (R3-2): textos y stickers se colocan en ese instante; el resto se aplica al clip de debajo.
      e.preventDefault()
      const under = track ? clipAt(track, time) : null
      void applyResource(resource, { time, trackId: track?.kind === 'graphics' ? track.id : undefined, clipIds: under ? [under.id] : [] })
      return
    }
    const mediaId = e.dataTransfer.getData(MEDIA_MIME)
    if (!mediaId) return
    e.preventDefault()
    ed.actions.addMedia(mediaId, time, track?.id)
  }
  const acceptDrag = (e: React.DragEvent) => {
    if (e.dataTransfer.types.includes(MEDIA_MIME) || e.dataTransfer.types.includes(RESOURCE_MIME)) e.preventDefault()
  }

  // ---- Valores mostrados durante un arrastre -----------------------------------------------------
  const overrideFor = (clip: Clip) => {
    if (!drag) return undefined
    if (drag.kind === 'move' && (drag.ids.includes(clip.id) || drag.linked.includes(clip.id))) {
      return { start: clip.timeline_start + drag.dt, duration: clip.duration, sourceIn: clip.source_in ?? 0, invalid: !drag.valid }
    }
    if (drag.kind === 'trim' && drag.id === clip.id) {
      if (drag.edge === 'start') {
        const delta = drag.time - clip.timeline_start
        return { start: drag.time, duration: clip.duration - delta, sourceIn: (clip.source_in ?? 0) + delta }
      }
      return { start: clip.timeline_start, duration: drag.time - clip.timeline_start, sourceIn: clip.source_in ?? 0 }
    }
    return undefined
  }

  const cueBlocks = useMemo(() => {
    const byCue = issuesByCue(ed.captions?.report.issues ?? [])
    return (ed.captions?.cues ?? []).map((cue) => ({ cue, severity: worstSeverity(byCue.get(cue.id) ?? []) }))
  }, [ed.captions])
  const [rulerFrom, rulerTo] = rulerWindow(scrollX, viewport, lanePx)
  const dragging = useMemo(
    () => new Set(drag?.kind === 'move' ? [...drag.ids, ...drag.linked] : drag?.kind === 'trim' ? [drag.id] : []),
    [drag],
  )
  const ticks = useMemo(() => rulerTicks(zoom, pxToFlicks(rulerFrom, zoom), pxToFlicks(rulerTo, zoom)), [zoom, rulerFrom, rulerTo])
  const empty = tracks.length === 0

  return (
    <section className="timeline" aria-label="Línea de tiempo">
      <TimelineToolbar
        selectionSize={selection.size}
        selectedVideo={selectedVideo}
        selectedLinked={selectedLinked}
        selectedGrouped={selectedGrouped}
        zoomOut={() => setZoom(Math.max(MIN_ZOOM, zoom / 1.25))}
        zoomIn={() => setZoom(Math.min(MAX_ZOOM, zoom * 1.25))}
        zoomLog={{ min: Math.log(MIN_ZOOM), max: Math.log(MAX_ZOOM), value: Math.log(zoom), set: (v) => setZoom(Math.exp(v)) }}
        fit={() => setZoom(fitZoom(end, viewport - HEADER_W))}
      />
      {menu && <ContextMenu x={menu.x} y={menu.y} items={menu.items} onClose={() => setMenu(null)} />}
      {scope.length > 0 && (
        <nav className="tl-scope" aria-label="Clip compuesto abierto">
          <button className="link" onClick={() => leaveSequence(0)}>Montaje principal</button>
          {scope.map((s, i) => (
            <span key={s.id}>
              <span aria-hidden> › </span>
              {i < scope.length - 1 ? (
                <button className="link" onClick={() => leaveSequence(i + 1)}>{s.name}</button>
              ) : (
                <strong aria-current="page">{s.name}</strong>
              )}
            </span>
          ))}
          <span className="muted small">Editando dentro del clip compuesto: los cambios se ven en todas sus copias.</span>
        </nav>
      )}

      <div className="tl-scroll" ref={scroller} onScroll={(e) => scrollFrame.push(e.currentTarget.scrollLeft)}>
        <div className="tl-inner" style={{ width: HEADER_W + lanePx }}>
          {box && (
            <div
              className="tl-marquee"
              aria-hidden
              style={{ left: Math.min(box.x0, box.x1), top: Math.min(box.y0, box.y1), width: Math.abs(box.x1 - box.x0), height: Math.abs(box.y1 - box.y0) }}
            />
          )}
          <div className="tl-row tl-ruler-row" style={{ height: RULER_H }}>
            <div className="tl-corner" style={{ width: HEADER_W }} />
            <div className="tl-ruler" style={{ width: lanePx }} onPointerDown={onRulerDown}>
              <RulerTicks ticks={ticks} zoom={zoom} />
              {ed.aiCuts.map((c) => (
                <div
                  key={`${c.id}-${c.start}`}
                  className={`ai-cut ${c.accepted ? 'accepted' : ''}`}
                  style={{ left: flicksToPx(c.start, zoom), width: Math.max(2, flicksToPx(c.end - c.start, zoom)) }}
                  title={c.accepted ? 'Corte aceptado de la IA' : 'Corte propuesto por la IA'}
                />
              ))}
              {ed.markers.map((m) => (
                <button
                  key={m.id}
                  className="tl-flag"
                  data-testid="marker-flag"
                  style={{ left: flicksToPx(m.time, zoom), color: MARKER_COLORS.find((c) => c.id === m.color)?.css }}
                  title={[m.name ?? 'Marcador', m.comment].filter(Boolean).join('\n') + '\nDoble clic para editarlo'}
                  onPointerDown={(e) => e.stopPropagation()}
                  onClick={() => ed.actions.seek(m.time)}
                  onDoubleClick={() => ed.actions.editMarker(m.id)}
                  aria-label={`Marcador: ${m.name ?? 'sin nombre'}`}
                >
                  {m.name && zoom >= 30 && <span>{m.name}</span>}
                </button>
              ))}
            </div>
          </div>

          <CommentLane
            headerWidth={HEADER_W}
            laneWidth={lanePx}
            height={commentH}
            open={commentsOpen}
            onToggle={() => setCommentsOpen((v) => !v)}
            xToTime={xToTime}
            threshold={threshold}
          />

          {tracks.map((track) => (
            <div key={track.id} className="tl-row" style={{ height: TRACK_H }}>
              <div className="tl-header-wrap" style={{ width: HEADER_W }}>
                <TrackHeader track={track} selected={selectedTrackId === track.id} onSelect={() => setSelectedTrackId(track.id)} />
              </div>
              <div
                className={`tl-lane ${track.kind} ${track.locked ? 'locked' : ''} ${drag?.kind === 'move' && drag.dest === track.id ? 'drop-target' : ''}`}
                style={{ width: lanePx }}
                data-track-id={track.id}
                onPointerDown={(e) => {
                  if (e.target !== e.currentTarget || e.button !== 0) return
                  startBox(e, track.id)
                }}
                onDragOver={acceptDrag}
                onDrop={(e) => onDropOnLane(e, track)}
                onContextMenu={onLaneContextMenu}
              >
                {visibleClips(track.clips, zoom, rulerFrom, rulerTo, dragging).map((clip) => (
                  <ClipView
                    key={clip.id}
                    clip={clip}
                    track={track}
                    media={mediaById.get(clip.media_id ?? '')}
                    zoom={zoom}
                    selected={selection.has(clip.id)}
                    override={overrideFor(clip)}
                    onPointerDown={stable.onPointerDown}
                    onTrimDown={stable.onTrimDown}
                    onContextMenu={stable.onContextMenu}
                    onOpen={stable.onOpen}
                  />
                ))}
              </div>
            </div>
          ))}

          {cueBlocks.length > 0 && (
            <div className="tl-row" style={{ height: 36 }}>
              <div className="tl-header-wrap" style={{ width: HEADER_W }}>
                <div className="tl-header">
                  <div className="tl-name">
                    <span className="tl-kind" aria-hidden>
                      <Captions size={14} />
                    </span>
                    <span className="tl-title">Subtítulos</span>
                  </div>
                </div>
              </div>
              <div className="tl-lane captions" style={{ width: lanePx }}>
                {visibleCues(cueBlocks, zoom, rulerFrom, rulerTo).map(({ cue, severity }) => (
                  <button
                    key={cue.id}
                    className={`cue-block ${severity ?? ''} ${ed.selectedCueId === cue.id ? 'selected' : ''}`}
                    style={{ left: flicksToPx(cue.start, zoom), width: Math.max(4, flicksToPx(cue.end - cue.start, zoom)) }}
                    title={cue.text}
                    onClick={() => ed.actions.selectCue(cue.id)}
                  >
                    {cue.text}
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="tl-row tl-drop-row" style={{ minHeight: empty ? 120 : 40 }}>
            <div style={{ width: HEADER_W }} className="tl-header-wrap" />
            <div className="tl-lane tl-new" style={{ width: lanePx }} onDragOver={acceptDrag} onDrop={(e) => onDropOnLane(e, null)}>
              <span className="muted small">
                {empty
                  ? 'Arrastra un medio de la biblioteca aquí, o pulsa «+» en un medio, para empezar el montaje.'
                  : 'Suelta aquí para crear una pista nueva'}
              </span>
            </div>
          </div>

          <Playhead scroller={scroller} />
        </div>
      </div>
    </section>
  )
}

/** Línea del cabezal: se suscribe al reproductor (30 Hz) sin volver a dibujar los clips. */
function Playhead({ scroller }: { scroller: React.RefObject<HTMLDivElement | null> }) {
  const { player, zoom } = useEditor()
  const snapshot = usePlayerSnapshot(player)
  const x = HEADER_W + flicksToPx(snapshot.time, zoom)

  useEffect(() => {
    const el = scroller.current
    if (!el || !snapshot.playing) return
    if (x > el.scrollLeft + el.clientWidth - 60) el.scrollLeft = x - HEADER_W - 40
    else if (x < el.scrollLeft + HEADER_W) el.scrollLeft = Math.max(0, x - HEADER_W - 40)
  }, [x, snapshot.playing, scroller])

  return (
    <div className="tl-playhead" style={{ left: x }} aria-hidden>
      <div className="tl-playhead-head" />
    </div>
  )
}

/** Marcas de la regla: aparte y con `memo`, para que arrastrar un clip no las vuelva a montar (A9-P2). */
const RulerTicks = memo(function RulerTicks({ ticks, zoom }: { ticks: Tick[]; zoom: number }) {
  return (
    <>
      {ticks.map((t) => (
        <div key={t.t} className={`tick ${t.major ? 'major' : ''}`} style={{ left: flicksToPx(t.t, zoom) }}>
          {t.label && <span>{t.label}</span>}
        </div>
      ))}
    </>
  )
})
