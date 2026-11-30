import { useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import {
  AudioLines, Captions, Clock, Gauge, GitBranch, Brain, Film, ListChecks, MessageSquareText, Palette, Rows3, Shapes,
  SlidersHorizontal, Sparkles, Sticker, Type, UserRound, Video, WandSparkles, X, Music, Blend, Clapperboard, type LucideIcon,
} from 'lucide-react'
import { api, bridge, mediaUrl } from '../../api/client'
import type { CaptionsOverview, ColorParams, CommentItem, FontFamily } from '../../api/types'
import { expandCompounds } from '../../render/nested'
import { TimelinePlayer } from '../../render/player'
import { fileName } from '../../shared/media'
import { useProject } from '../../state/project'
import { CaptionsPanel } from '../captions/CaptionsPanel'
import { discardStyleDraftUnless } from '../captions/styleDraftStore'
import { HistoryPanel } from '../history/HistoryPanel'
import { ModelsPanel } from '../models/ModelsPanel'
import { Inspector } from '../inspector/Inspector'
import { JobsPanel } from '../jobs/JobsPanel'
import { JobsDock, readAutoOpen, writeAutoOpen } from '../jobs/JobsDock'
import { MediaLibrary } from '../media-library/MediaLibrary'
import { MontagePreview } from '../preview/MontagePreview'
import { RenderedPreview } from '../preview/RenderedPreview'
import { Viewer } from '../preview/Viewer'
import { CommentsPanel } from '../review/CommentsPanel'
import { selectionSpan } from '../export/range'
import { ProfilePanel } from '../profiles/ProfilePanel'
import { VersionsPanel } from '../versions/VersionsPanel'
import { MemoryPanel } from '../memory/MemoryPanel'
import { companionIds, frameLength, snapFrame } from '../timeline/math'
import { Timeline } from '../timeline/Timeline'
import { AiEditPanel } from '../ai-edit/AiEditPanel'
import { AudioPanel } from '../audio/AudioPanel'
import { ColorPanel } from '../color/ColorPanel'
import { EffectsPanel } from '../effects/EffectsPanel'
import { GraphicsPanel } from '../graphics/GraphicsPanel'
import { ResourceLibrary } from '../library/ResourceLibrary'
import {
  EditorCtx, neighbourMarker, type AiCut, type ClipboardItem, type ColorDraft, type CommentEditorTarget, type EditorActions, type EditorState,
  type PreviewClick, type PreviewRender,
} from './EditorContext'
import { MarkerDialog } from '../timeline/MarkerDialog'
import { PasteAttributesDialog } from '../timeline/PasteAttributesDialog'
import { useScreenActive } from '../../shared/screen'
import { Splitter } from '../../shared/Splitter'
import {
  clampSize, gridColumns, inspectorTabs, INSPECTOR_LABELS, LIBRARY_LABELS, PANEL_LABELS, parseLayouts, parseSizes, pickTab, summarize,
  type ExtraPanel, type Layout, type SavedLayout,
  type InspectorTab, type LibraryTab, type Sizes,
} from './layout'
import { MenuHostCtx } from './menuHost'
import type { EditorCommands } from './menus'
import { type ActionId, GLOBAL_ACTIONS, actionFor, comboLabel, comboOf, escapeBelongsElsewhere } from './shortcuts'
import { LayoutsDialog } from './LayoutsDialog'
import { ShortcutsDialog } from './ShortcutsDialog'
import { useKeymap } from './useKeymap'

type CenterTab = 'montage' | 'source' | 'render'

const LIBRARY_ICONS: Record<LibraryTab, LucideIcon> = {
  media: Film, audio: Music, text: Type, stickers: Sticker, effects: Sparkles, transitions: Blend, filters: Palette,
  animations: Clapperboard, captions: Captions,
}
const INSPECTOR_ICONS: Record<InspectorTab, LucideIcon> = {
  project: SlidersHorizontal, track: Rows3, graphic: Shapes, video: Video, audio: AudioLines, color: Palette, effects: Sparkles,
  speed: Gauge,
}
const PANEL_ICONS: Record<ExtraPanel, LucideIcon> = {
  ai: WandSparkles, comments: MessageSquareText, versions: GitBranch, profile: UserRound, memory: Brain, jobs: ListChecks, history: Clock,
}
const SIZES_KEY = 'vedit.layout.v1'

const LAYOUTS_KEY = 'vedit.layouts.v1'

function loadSizes(): Sizes {
  try {
    return parseSizes(localStorage.getItem(SIZES_KEY))
  } catch {
    return parseSizes(null)
  }
}

/** Zonas laterales ocultas (se guardan junto a los tamaños). */
function loadHidden(): { hideLeft: boolean; hideRight: boolean } {
  try {
    const v = JSON.parse(localStorage.getItem(SIZES_KEY) ?? '{}') as Record<string, unknown>
    return { hideLeft: v.hideLeft === true, hideRight: v.hideRight === true }
  } catch {
    return { hideLeft: false, hideRight: false }
  }
}

/** GET de texto plano con el token de la sesión (el ASS de los subtítulos). */
async function fetchText(path: string): Promise<string> {
  const b = bridge()
  const res = await fetch(b.apiBase + path, { headers: b.token ? { 'X-Vedit-Token': b.token } : {} })
  if (!res.ok) throw new Error(`Error ${res.status}`)
  return res.text()
}

/** ¿Es la tecla de esta letra? Por código físico (con Ctrl+Alt, AltGr en teclados españoles, `key` puede no ser la
 *  letra) o por la letra (los eventos sin código, como los sintéticos). */

const isTyping = (t: EventTarget | null) =>
  t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement || t instanceof HTMLSelectElement || (t instanceof HTMLElement && t.isContentEditable)

export function Editor() {
  const { project, media, edit, undo, redo, jobs, fullDocument, scope, enterSequence } = useProject()
  const doc = project!.document
  const tracks = doc.timeline.tracks
  const rate = doc.settings.fps

  const [stage, setStage] = useState<HTMLDivElement | null>(null)
  const player = useMemo(() => (stage ? new TimelinePlayer(stage) : null), [stage])
  useEffect(() => () => player?.dispose(), [player])

  const [centerTab, setCenterTab] = useState<CenterTab>('montage')
  const [previewRender, setPreviewRender] = useState<PreviewRender | null>(null)
  const [libraryTab, setLibraryTab] = useState<LibraryTab>('media')
  const [inspectorWanted, setInspectorWanted] = useState<InspectorTab | null>(null)
  const [panel, setPanel] = useState<ExtraPanel | null>(null)
  const [sizes, setSizes] = useState<Sizes>(loadSizes)
  const [hidden, setHidden] = useState(loadHidden)
  const setHiddenZonesRef = useRef<(h: { hideLeft: boolean; hideRight: boolean }) => void>(() => undefined)
  const [layoutsOpen, setLayoutsOpen] = useState(false)
  const [savedLayouts, setSavedLayouts] = useState<SavedLayout[]>(() => {
    try {
      return parseLayouts(localStorage.getItem(LAYOUTS_KEY))
    } catch {
      return []
    }
  })
  const saveLayouts = (list: SavedLayout[]) => {
    setSavedLayouts(list)
    try {
      localStorage.setItem(LAYOUTS_KEY, JSON.stringify(list))
    } catch {
      /* sin almacenamiento: solo durante esta sesión */
    }
  }
  const [sourceId, setSourceId] = useState<string | null>(null)
  const [selection, setSelection] = useState<ReadonlySet<string>>(new Set())
  const [selectedTrackId, setSelectedTrackId] = useState<string | null>(null)
  const [zoom, setZoom] = useState(60)
  const [snap, setSnap] = useState(true)
  const [comments, setComments] = useState<CommentItem[]>([])
  const [commentEditor, setCommentEditor] = useState<CommentEditorTarget | null>(null)
  const [captions, setCaptions] = useState<CaptionsOverview | null>(null)
  const [assText, setAssText] = useState<string | null>(null)
  const [fonts, setFonts] = useState<FontFamily[]>([])
  const [selectedCueId, setSelectedCueId] = useState<string | null>(null)
  const [showSubtitles, setShowSubtitles] = useState(true)
  const [autoOpenJobs, setAutoOpenJobs] = useState(readAutoOpen)
  const [modelsOpen, setModelsOpen] = useState(false)
  const [shortcutsOpen, setShortcutsOpen] = useState(false)
  const keymap = useKeymap()
  const [aiCuts, setAiCuts] = useState<AiCut[]>([])
  const [colorDraft, setColorDraft] = useState<ColorDraft | null>(null)
  const [colorBypass, setColorBypass] = useState(false)
  const [clipboard, setClipboard] = useState<ClipboardItem[]>([])
  const [pasteAttrsOpen, setPasteAttrsOpen] = useState(false)
  const [markerId, setMarkerId] = useState<string | null>(null)
  const markers = useMemo(() => doc.timeline.markers ?? [], [doc.timeline.markers])
  const [eyedropper, setEyedropperState] = useState<((click: PreviewClick) => void) | null>(null)
  const setEyedropper = useCallback((fn: ((click: PreviewClick) => void) | null) => setEyedropperState(() => fn), [])

  const mediaById = useMemo(() => new Map(media.map((m) => [m.id, m])), [media])

  // El reproductor recibe el montaje; solo se reposicionan los clips activos si cambió la versión del proyecto.
  // Mientras se arrastra un deslizador de color, la vista previa usa el valor en edición (aún no confirmado).
  // Los clips compuestos se despliegan en sus clips (render/nested.ts).
  const montage = useMemo(
    () => expandCompounds(tracks, fullDocument?.sequences ?? [], { width: doc.settings.width, height: doc.settings.height }),
    [tracks, fullDocument, doc.settings.width, doc.settings.height],
  )
  const playerTracks = useMemo(() => {
    if (!colorDraft) return montage.tracks
    const ids = new Set(colorDraft.clipIds)
    return montage.tracks.map((t) =>
      t.clips.some((c) => ids.has(c.id))
        ? { ...t, clips: t.clips.map((c) => (ids.has(c.id) ? { ...c, params: { ...(c.params ?? {}), color: colorDraft.color } } : c)) }
        : t,
    )
  }, [montage, colorDraft])
  const lutFor = useCallback(async (color: ColorParams): Promise<Float32Array | null> => {
    try {
      const b = bridge()
      const res = await fetch(`${b.apiBase}/api/color/lut`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(b.token ? { 'X-Vedit-Token': b.token } : {}) },
        body: JSON.stringify({ color }),
      })
      return res.ok ? new Float32Array(await res.arrayBuffer()) : null
    } catch {
      return null
    }
  }, [])
  useEffect(() => {
    const { width, height, fps } = project!.document.settings
    player?.setSource({
      tracks: playerTracks, media, urlFor: (id) => mediaUrl(id, 'stream'), version: project!.version, lutFor,
      canvas: { width, height }, rate: fps,
    })
  }, [player, playerTracks, media, project, lutFor])
  useEffect(() => {
    player?.setColorBypass(colorBypass)
  }, [player, colorBypass])

  // Se descartan de la selección los clips que ya no existen (p. ej. tras deshacer).
  useEffect(() => {
    const alive = new Set(tracks.flatMap((t) => t.clips.map((c) => c.id)))
    const kept = [...selection].filter((id) => alive.has(id))
    if (kept.length !== selection.size) setSelection(new Set(kept))
    if (selectedTrackId && !tracks.some((t) => t.id === selectedTrackId)) setSelectedTrackId(null)
  }, [tracks, selection, selectedTrackId])

  // Los comentarios se recargan con cada versión del proyecto (anclados al contenido, su posición cambia con el montaje).
  useEffect(() => {
    api<{ comments: CommentItem[] }>('/api/project/comments')
      .then((r) => setComments(r.comments))
      .catch(() => setComments([]))
  }, [project?.version])

  // Subtítulos proyectados, informe de calidad y ASS de la vista previa: se recargan con cada versión del proyecto.
  useEffect(() => {
    let alive = true
    api<CaptionsOverview>('/api/project/captions')
      .then(async (ov) => {
        const ass = ov.cues.length > 0 ? await fetchText('/api/project/captions/ass') : null
        if (!alive) return
        setCaptions(ov)
        setAssText(ass)
      })
      .catch(() => alive && setCaptions(null))
    return () => {
      alive = false
    }
  }, [project?.version])
  // El estilo de subtítulos en borrador es de un proyecto: al abrir otro se descarta (etapa 8 original, F).
  useEffect(() => discardStyleDraftUnless(project?.path), [project?.path])
  useEffect(() => {
    api<{ fonts: FontFamily[] }>('/api/captions/styles')
      .then((r) => setFonts(r.fonts))
      .catch(() => setFonts([]))
  }, [])

  const actions: EditorActions = useMemo(() => {
    const frame = frameLength(rate)
    const seek = (t: number) => player?.seek(t)
    return {
      seek,
      stepFrames: (n) => {
        if (!player) return
        player.pause()
        player.seek(snapFrame(player.time, rate) + n * frame)
      },
      split: () => {
        if (!player) return
        const time = snapFrame(player.time, rate)
        const under = tracks.flatMap((t) => t.clips).filter((c) => c.timeline_start < time && time < c.timeline_start + c.duration)
        const chosen = under.filter((c) => selection.has(c.id)).map((c) => c.id)
        void edit({ op: 'clip.split', time, ...(chosen.length ? { clip_ids: chosen } : {}) })
      },
      deleteSelected: (ripple) => {
        if (selection.size === 0) return
        void edit({ op: 'clip.delete', clip_ids: [...selection], ripple }).then((r) => r && setSelection(new Set()))
      },
      addMedia: (mediaId, start, trackId) => {
        const m = mediaById.get(mediaId)
        const at = start ?? snapFrame(player?.time ?? 0, rate)
        void edit({
          op: 'clip.add', media_id: mediaId, start: at, name: m ? fileName(m.path) : undefined,
          ...(trackId ? { track_id: trackId } : {}),
        }).then((r) => {
          if (r?.info.clip_id) {
            setSelection(new Set([r.info.clip_id]))
            setSelectedTrackId(null)
          }
        })
      },
      copy: (cut = false) => {
        // Lo seleccionado más lo que va con ello: lo vinculado (un vídeo y su audio separado) y su grupo.
        const wanted = new Set(companionIds(tracks.flatMap((t) => t.clips), selection))
        const items = tracks.flatMap((t) => t.clips.filter((c) => wanted.has(c.id)).map((c) => ({ track_id: t.id, clip: c })))
        if (items.length === 0) return
        setClipboard(items)
        if (cut) void edit({ op: 'clip.delete', clip_ids: items.map((i) => i.clip.id) }).then((r) => r && setSelection(new Set()))
      },
      paste: (mode) => {
        if (clipboard.length === 0) return
        const time = snapFrame(player?.time ?? 0, rate)
        void edit({ op: 'clip.paste', items: clipboard, time, mode }).then((r) => {
          const ids = r?.info.clip_ids as string[] | undefined
          if (ids?.length) setSelection(new Set(ids))
        })
      },
      pasteAttributes: (groups) => {
        const source = clipboard[0]?.clip
        if (!source || selection.size === 0 || groups.length === 0) return
        void edit({
          op: 'clip.paste_attributes', clip_ids: [...selection], groups,
          source: { params: source.params ?? {}, automation: source.automation ?? {} },
        })
      },
      placeSource: (mode) => {
        if (!sourceId) return
        const m = mediaById.get(sourceId)
        void edit({
          op: 'clip.add', media_id: sourceId, start: snapFrame(player?.time ?? 0, rate), mode,
          name: m ? fileName(m.path) : undefined, ...(selectedTrackId ? { track_id: selectedTrackId } : {}),
        }).then((r) => r?.info.clip_id && setSelection(new Set([r.info.clip_id as string])))
      },
      detachAudio: () => {
        const ids = tracks.filter((t) => t.kind === 'video').flatMap((t) => t.clips.filter((c) => selection.has(c.id)).map((c) => c.id))
        if (ids.length) void edit({ op: 'clip.detach_audio', clip_ids: ids })
      },
      link: () => {
        if (selection.size > 1) void edit({ op: 'clip.link', clip_ids: [...selection] })
      },
      unlink: () => {
        if (selection.size > 0) void edit({ op: 'clip.unlink', clip_ids: [...selection] })
      },
      group: () => {
        if (selection.size > 1) void edit({ op: 'clip.group', clip_ids: [...selection] })
      },
      ungroup: () => {
        if (selection.size > 0) void edit({ op: 'clip.ungroup', clip_ids: [...selection] })
      },
      compound: () => {
        if (selection.size === 0) return
        void edit({ op: 'clip.compound', clip_ids: [...selection] }).then((r) => {
          if (r?.info.clip_id) setSelection(new Set([r.info.clip_id as string]))
        })
      },
      openCompound: (clipId) => {
        const seq = tracks.flatMap((t) => t.clips).find((c) => c.id === clipId)?.sequence
        if (!seq) return
        player?.pause()
        setSelection(new Set())
        enterSequence(seq)
      },
      uncompound: (clipId) => void edit({ op: 'clip.uncompound', clip_id: clipId }).then((r) => r && setSelection(new Set())),
      addTrack: (kind) => void edit({ op: 'track.add', kind }),
      selectAll: () => setSelection(new Set(tracks.flatMap((t) => t.clips.map((c) => c.id)))),
      addCommentAtPlayhead: () => {
        player?.pause()
        setCommentEditor({ id: null, time: snapFrame(player?.time ?? 0, rate) })
      },
      openCommentsPanel: () => setPanel('comments'),
      openInspector: (tab) => {
        setPanel(null)
        setInspectorWanted(tab)
      },
      openLibrary: setLibraryTab,
      openSource: () => setCenterTab('source'),
      selectCue: (id, seekTo = true) => {
        setSelectedCueId(id)
        if (!id) return
        setLibraryTab('captions')
        const cue = captions?.cues.find((c) => c.id === id)
        if (cue && seekTo) player?.seek(cue.start)
      },
      addMarker: () => {
        const time = snapFrame(player?.time ?? 0, rate)
        const here = markers.find((m) => m.time === time)
        if (here) setMarkerId(here.id)
        else void edit({ op: 'marker.add', time })
      },
      jumpMarker: (dir) => {
        if (!player) return
        const target = neighbourMarker(markers, snapFrame(player.time, rate), dir)
        if (target) {
          player.pause()
          player.seek(target.time)
        }
      },
      editMarker: setMarkerId,
    }
  }, [player, rate, tracks, selection, edit, mediaById, captions, clipboard, sourceId, selectedTrackId, markers, enterSequence])

  // ---- Atajos de teclado (solo con el editor a la vista, la vista del montaje y sin ventanas abiertas) ----
  const screenActive = useScreenActive()
  useEffect(() => {
    if (!screenActive) player?.pause() // al ir al inicio o a la caja de herramientas, el montaje no sigue sonando
  }, [screenActive, player])
  useEffect(() => {
    if (!screenActive) return
    // Cada combinación de teclas se busca en el mapa de atajos (los de fábrica o los cambiados por el usuario).
    const second = Math.round(rate.num / rate.den)
    const run: Record<ActionId, () => void> = {
      undo: () => void undo(),
      redo: () => void redo(),
      selectAll: actions.selectAll,
      copy: () => actions.copy(false),
      cut: () => actions.copy(true),
      paste: () => actions.paste('normal'),
      pasteInsert: () => actions.paste('insert'),
      pasteAttributes: () => setPasteAttrsOpen(true),
      delete: () => actions.deleteSelected(false),
      deleteRipple: () => actions.deleteSelected(true),
      deselect: () => setSelection(new Set()),
      split: actions.split,
      insertSource: () => actions.placeSource('insert'),
      overwriteSource: () => actions.placeSource('overwrite'),
      detachAudio: actions.detachAudio,
      link: actions.link,
      unlink: actions.unlink,
      group: actions.group,
      ungroup: actions.ungroup,
      snap: () => setSnap((v) => !v),
      zoomIn: () => setZoom((z) => Math.min(400, z * 1.25)),
      zoomOut: () => setZoom((z) => Math.max(4, z / 1.25)),
      playPause: () => player?.toggle(),
      frameBack: () => actions.stepFrames(-1),
      frameForward: () => actions.stepFrames(1),
      secondBack: () => actions.stepFrames(-second),
      secondForward: () => actions.stepFrames(second),
      goStart: () => actions.seek(0),
      goEnd: () => actions.seek(player?.end ?? 0),
      marker: actions.addMarker,
      editMarker: () => {
        const at = snapFrame(player?.time ?? 0, rate)
        const target = markers.find((m) => m.time === at) ?? neighbourMarker(markers, at + 1, -1)
        if (target) actions.editMarker(target.id)
      },
      nextMarker: () => actions.jumpMarker(1),
      prevMarker: () => actions.jumpMarker(-1),
    }
    const onKey = (e: KeyboardEvent) => {
      if (isTyping(e.target) || document.querySelector('[role=dialog]')) return
      const combo = comboOf(e)
      const id = combo ? actionFor(keymap, combo) : null
      if (!id || (centerTab !== 'montage' && !GLOBAL_ACTIONS.has(id))) return
      if (id === 'deselect' && escapeBelongsElsewhere(e.target as Element | null, document)) return
      run[id]()
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [actions, centerTab, player, undo, redo, rate, markers, screenActive, keymap])

  // Al salir de la vista del montaje se pausa y se liberan sus elementos de video: cada uno mantiene una conexión abierta
  // con el servicio y, junto al visor del medio original, agotaban las del navegador (el visor dejaba de dar imagen).
  useEffect(() => {
    if (centerTab !== 'montage') player?.suspend()
    else player?.resume()
  }, [centerTab, player])

  const openModels = useCallback(() => setModelsOpen(true), [])
  const openPasteAttributes = useCallback(() => setPasteAttrsOpen(true), [])
  const showPreviewRender = useCallback((r: EditorState['previewRender']) => {
    setPreviewRender(r)
    setCenterTab('render')
  }, [])
  // Memorizado (A9-P4): un objeto nuevo en cada render de Editor (p. ej. al refrescar la lista de tareas) volvía a dibujar
  // todo lo que usa el contexto, línea de tiempo incluida.
  const subtitlesShown = showSubtitles && scope.length === 0
  const state: EditorState = useMemo(
    () => ({
      // Dentro de un clip compuesto no se dibujan los subtítulos: son del montaje principal (sus tiempos no valen dentro).
      player, tracks, media, mediaById, comments, commentEditor, setCommentEditor, markers, captions, assText, fonts, selectedCueId,
      setSelectedCueId, showSubtitles: subtitlesShown, compoundApprox: montage.approximate, setShowSubtitles, openModels, aiCuts,
      setAiCuts, colorDraft, setColorDraft, colorBypass, setColorBypass, eyedropper, setEyedropper, rate, selection, setSelection,
      selectedTrackId, setSelectedTrackId, zoom, setZoom, snap, setSnap, sourceId, clipboard, openPasteAttributes, actions,
      previewRender, showPreviewRender,
    }),
    [
      player, tracks, media, mediaById, comments, commentEditor, setCommentEditor, markers, captions, assText, fonts, selectedCueId,
      setSelectedCueId, subtitlesShown, montage.approximate, setShowSubtitles, openModels, aiCuts, setAiCuts, colorDraft,
      setColorDraft, colorBypass, setColorBypass, eyedropper, setEyedropper, rate, selection, setSelection, selectedTrackId,
      setSelectedTrackId, zoom, setZoom, snap, setSnap, sourceId, clipboard, openPasteAttributes, actions, previewRender,
      showPreviewRender,
    ],
  )
  const uncertainWords = captions?.sets.reduce((n, s) => n + s.uncertain, 0) ?? 0
  const sourceItem = media.find((m) => m.id === sourceId) ?? null
  const activeJobs = jobs.filter((j) => ['queued', 'running', 'cancelling'].includes(j.status)).length
  const pendingComments = comments.filter((c) => c.status === 'pending').length

  const onSelectMedia = useCallback(
    (id: string) => {
      setSourceId(id)
    },
    [],
  )

  // ---- Inspector según lo seleccionado ---------------------------------------------------------------
  const summary = useMemo(() => summarize(tracks, selection, selectedTrackId, mediaById), [tracks, selection, selectedTrackId, mediaById])
  const tabs = inspectorTabs(summary)
  const inspectorTab = pickTab(tabs, inspectorWanted)

  // ---- Órdenes para la barra de menús (Archivo, Editar, Herramientas, Ver, Ayuda) ---------------------
  const setMenuCommands = useContext(MenuHostCtx)
  const commands = useMemo<EditorCommands>(() => {
    const chosen = tracks.flatMap((t) => t.clips.filter((c) => selection.has(c.id)).map((c) => ({ c, t })))
    return {
      actions,
      selectionSize: selection.size,
      selectedLinked: chosen.some(({ c }) => !!c.link),
      selectedGrouped: chosen.some(({ c }) => !!c.group),
      hasVideoSelected: chosen.some(({ t }) => t.kind === 'video'),
      hasClipboard: clipboard.length > 0,
      hasSource: !!sourceId,
      snap,
      toggleSnap: () => setSnap((v) => !v),
      showSubtitles,
      toggleSubtitles: () => setShowSubtitles((v) => !v),
      autoOpenJobs,
      toggleAutoOpenJobs: () => {
        writeAutoOpen(!autoOpenJobs)
        setAutoOpenJobs(!autoOpenJobs)
      },
      togglePlay: () => player?.toggle(),
      zoomIn: () => setZoom((z) => Math.min(400, z * 1.25)),
      zoomOut: () => setZoom((z) => Math.max(4, z / 1.25)),
      showingSource: centerTab === 'source',
      toggleSource: () => setCenterTab((t) => (t === 'source' ? 'montage' : 'source')),
      openPasteAttributes: () => setPasteAttrsOpen(true),
      openPanel: setPanel,
      openModels: () => setModelsOpen(true),
      playhead: () => snapFrame(player?.time ?? 0, rate),
      selectedSpan: selectionSpan(tracks, selection),
      keyLabel: (id) => (keymap[id][0] ? comboLabel(keymap[id][0]) : undefined),
      openShortcuts: () => setShortcutsOpen(true),
      showLibrary: !hidden.hideLeft,
      showInspector: !hidden.hideRight,
      toggleLibrary: () => setHiddenZonesRef.current({ ...hidden, hideLeft: !hidden.hideLeft }),
      toggleInspector: () => setHiddenZonesRef.current({ ...hidden, hideRight: !hidden.hideRight }),
      openLayouts: () => setLayoutsOpen(true),
    }
  }, [actions, tracks, selection, clipboard, sourceId, snap, showSubtitles, autoOpenJobs, player, centerTab, rate, keymap, hidden])
  useEffect(() => setMenuCommands(commands), [commands, setMenuCommands])
  useEffect(() => () => setMenuCommands(null), [setMenuCommands])

  // ---- Tamaños de las zonas (se recuerdan entre sesiones) ----------------------------------------------
  const store = (next: Sizes, h = hidden) => {
    try {
      localStorage.setItem(SIZES_KEY, JSON.stringify({ ...next, ...h }))
    } catch {
      /* sin almacenamiento: se usan los tamaños de esta sesión */
    }
  }
  const resize = (key: keyof Sizes, value: number) =>
    setSizes((s) => {
      const available = key === 'timeline' ? window.innerHeight : window.innerWidth
      const next = { ...s, [key]: clampSize(key, value, s, available) }
      store(next)
      return next
    })
  const setHiddenZones = (h: { hideLeft: boolean; hideRight: boolean }) => {
    setHidden(h)
    store(sizes, h)
  }
  setHiddenZonesRef.current = setHiddenZones
  /** Aplica un diseño: tamaños (ajustados a esta ventana), zonas laterales y pestañas. */
  const applyLayout = (l: Layout) => {
    const w = window.innerWidth
    let next = { ...l.sizes }
    next = { ...next, left: clampSize('left', next.left, next, w), right: clampSize('right', next.right, next, w) }
    next = { ...next, timeline: clampSize('timeline', next.timeline, next, window.innerHeight) }
    const h = { hideLeft: l.hideLeft, hideRight: l.hideRight }
    setSizes(next)
    setHidden(h)
    store(next, h)
    setLibraryTab(l.library)
    setInspectorWanted(l.inspector)
    setPanel(null)
  }
  const currentLayout = (): Layout => ({ sizes, ...hidden, library: libraryTab, inspector: inspectorWanted })
  const PanelIcon = panel ? PANEL_ICONS[panel] : null

  return (
    <EditorCtx.Provider value={state}>
      <div
        className="editor"
        style={{ '--left-w': `${sizes.left}px`, '--right-w': `${sizes.right}px`, '--tl-h': `${sizes.timeline}px`, gridTemplateColumns: gridColumns(hidden) } as React.CSSProperties}
      >
        <section className={`zone library-zone${hidden.hideLeft ? ' collapsed' : ''}`} aria-label="Bibliotecas" aria-hidden={hidden.hideLeft || undefined}>
          <div className="zone-tabs resource-tabs" role="tablist" aria-label="Biblioteca">
            {(Object.keys(LIBRARY_LABELS) as LibraryTab[]).map((id) => {
              const Icon = LIBRARY_ICONS[id]
              return (
                <button key={id} role="tab" aria-selected={libraryTab === id} onClick={() => setLibraryTab(id)} title={LIBRARY_LABELS[id]}>
                  <Icon size={16} aria-hidden />
                  <span>{LIBRARY_LABELS[id]}</span>
                  {id === 'captions' && uncertainWords > 0 && (
                    <span className="count warn" title="Palabras dudosas por revisar">
                      {uncertainWords}
                    </span>
                  )}
                </button>
              )
            })}
          </div>
          <div className="zone-body">
            {libraryTab === 'media' && <MediaLibrary selected={sourceId} onSelect={onSelectMedia} onOpenSource={() => setCenterTab('source')} />}
            {libraryTab === 'audio' && (
              <MediaLibrary selected={sourceId} onSelect={onSelectMedia} onOpenSource={() => setCenterTab('source')} kinds={['audio']}
                note="Aquí salen el audio y la música que importes. Los sonidos y la música con licencia abierta llegarán cuando apruebes cuáles descargar." />
            )}
            {libraryTab === 'text' && (
              <ResourceLibrary tab="text">
                <GraphicsPanel part="ideas" />
              </ResourceLibrary>
            )}
            {(['stickers', 'effects', 'transitions', 'filters', 'animations'] as const).includes(libraryTab as 'stickers') && (
              <ResourceLibrary tab={libraryTab} />
            )}
            {libraryTab === 'captions' && <CaptionsPanel />}
          </div>
        </section>
        <Splitter orientation="vertical" label="Ancho de las bibliotecas" value={sizes.left} onChange={(v) => resize('left', v)}
          className={`split-left${hidden.hideLeft ? ' collapsed' : ''}`} />
        <div className="center">
          <div className="tabs small-tabs" role="tablist">
            <button role="tab" aria-selected={centerTab === 'montage'} onClick={() => setCenterTab('montage')}>
              Montaje
            </button>
            <button role="tab" aria-selected={centerTab === 'source'} onClick={() => setCenterTab('source')}>
              Medio original
            </button>
            {previewRender && (
              <button role="tab" aria-selected={centerTab === 'render'} onClick={() => setCenterTab('render')}
                title="El tramo renderizado: se ve y se oye como en la exportación">
                Renderizado
              </button>
            )}
          </div>
          <div className="center-body" hidden={centerTab !== 'montage'}>
            <MontagePreview setStage={setStage} />
          </div>
          {centerTab === 'source' && <Viewer item={sourceItem} />}
          {centerTab === 'render' && previewRender && (
            <RenderedPreview render={previewRender} onBack={() => setCenterTab('montage')} />
          )}
        </div>
        <Splitter orientation="vertical" label="Ancho del inspector" value={sizes.right} invert onChange={(v) => resize('right', v)}
          className={`split-right${hidden.hideRight ? ' collapsed' : ''}`} />
        <aside className={`zone side${hidden.hideRight ? ' collapsed' : ''}`} aria-label={panel ? PANEL_LABELS[panel] : 'Inspector'}
          aria-hidden={hidden.hideRight || undefined}>
          {panel && PanelIcon ? (
            <div className="zone-tabs panel-title">
              <PanelIcon size={16} aria-hidden />
              <strong>{PANEL_LABELS[panel]}</strong>
              <span className="spacer" />
              <button className="icon-btn" onClick={() => setPanel(null)} title="Cerrar y volver al inspector" aria-label="Cerrar el panel">
                <X size={16} aria-hidden />
              </button>
            </div>
          ) : (
            <div className="zone-tabs" role="tablist" aria-label="Inspector">
              {tabs.map((id) => {
                const Icon = INSPECTOR_ICONS[id]
                return (
                  <button key={id} role="tab" aria-selected={inspectorTab === id} onClick={() => setInspectorWanted(id)} title={INSPECTOR_LABELS[id]}>
                    <Icon size={16} aria-hidden />
                    <span>{INSPECTOR_LABELS[id]}</span>
                  </button>
                )
              })}
              <span className="spacer" />
              {activeJobs > 0 && (
                <button className="jobs-chip" onClick={() => setPanel('jobs')} title="Ver las tareas en curso">
                  <ListChecks size={14} aria-hidden />
                  {activeJobs}
                </button>
              )}
              {pendingComments > 0 && (
                <button className="jobs-chip" onClick={() => setPanel('comments')} title="Comentarios pendientes de interpretar">
                  <MessageSquareText size={14} aria-hidden />
                  {pendingComments}
                </button>
              )}
            </div>
          )}
          <div className="side-body">
            {panel === 'ai' && <AiEditPanel />}
            {panel === 'comments' && <CommentsPanel />}
            {panel === 'versions' && <VersionsPanel />}
            {panel === 'profile' && <ProfilePanel />}
            {panel === 'memory' && <MemoryPanel />}
            {panel === 'jobs' && <JobsPanel />}
            {panel === 'history' && <HistoryPanel />}
            {!panel && (inspectorTab === 'project' || inspectorTab === 'track') && <Inspector />}
            {!panel && inspectorTab === 'graphic' && <GraphicsPanel part="selected" />}
            {!panel && inspectorTab === 'video' && <Inspector section="video" />}
            {!panel && inspectorTab === 'audio' && (
              <>
                {summary.kind === 'clips' && <Inspector section="audio" />}
                <AudioPanel />
              </>
            )}
            {!panel && inspectorTab === 'color' && <ColorPanel />}
            {!panel && inspectorTab === 'effects' && <EffectsPanel />}
            {!panel && inspectorTab === 'speed' && <Inspector section="speed" />}
          </div>
        </aside>
        <Splitter orientation="horizontal" label="Alto de la línea de tiempo" value={sizes.timeline} invert onChange={(v) => resize('timeline', v)} className="split-timeline" />
        <Timeline />
      </div>
      <JobsDock
        enabled={autoOpenJobs}
        sidePanelOpen={panel === 'jobs' && !hidden.hideRight}
        onOpenPanel={() => {
          setPanel('jobs')
          if (hidden.hideRight) setHiddenZonesRef.current({ ...hidden, hideRight: false })
        }}
      />
      {pasteAttrsOpen && <PasteAttributesDialog onClose={() => setPasteAttrsOpen(false)} />}
      {markerId && markers.some((m) => m.id === markerId) && <MarkerDialog marker={markers.find((m) => m.id === markerId)!} onClose={() => setMarkerId(null)} />}
      {shortcutsOpen && <ShortcutsDialog onClose={() => setShortcutsOpen(false)} />}
      {layoutsOpen && (
        <LayoutsDialog saved={savedLayouts} onSave={saveLayouts} onApply={applyLayout} current={currentLayout} onClose={() => setLayoutsOpen(false)} />
      )}
      {modelsOpen && (
        <div className="modal-backdrop" onKeyDown={(e) => e.key === 'Escape' && setModelsOpen(false)}>
          <div className="modal wide" role="dialog" aria-modal="true" aria-label="Modelos de IA">
            <div className="panel-head">
              <h2>Modelos de IA (locales)</h2>
              <button className="icon" onClick={() => setModelsOpen(false)} aria-label="Cerrar">
                <X size={14} aria-hidden />
              </button>
            </div>
            <ModelsPanel />
          </div>
        </div>
      )}
    </EditorCtx.Provider>
  )
}
