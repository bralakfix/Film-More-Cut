// Reproductor del montaje: gobierna un <video>/<audio>/<img>/<canvas> por clip activo con un reloj maestro.
// El tiempo manda el reloj, no los elementos: cada tic se corrige la deriva de los clips activos y se
// precargan los clips que entran en el siguiente segundo para que los cortes sean continuos.
//
// Por cada clip de imagen, la cadena es: elemento → color (WebGL, LUT) → efectos y máscara (WebGL, plugins) → CSS
// (opacidad, escala, zoom, posición). Los clips de gráficos son lienzos 2D que dibuja `drawScene`. Durante una
// transición, los dos clips quedan ocultos y un lienzo WebGL mezcla sus fotogramas con el shader del plugin.
import type { Clip, MediaItem, Track } from '../api/types'
import { describeMediaError, reportFailure } from '../shared/diagnostics'
import { FLICKS_PER_SECOND as F } from '../shared/timebase'
import { ColorGrader } from './colorGL'
import { EffectChain, TransitionRenderer, fittedSize, sourceSize, type EffectDef, type MaskDef } from './effectGL'
import { pluginStore } from './pluginStore'
import {
  anySolo, audioGain, blendCss, clipSpeed, findTransitions, isGraded, layerZ, mediaSeconds, restack, skipTarget, transitionAt, transitionSpans, visualStyle,
  type ClipTransitionSpan, type TransitionInfo,
} from './playerMath'
import { drawScene, type Resources } from './scene/draw'
import { isAnimated } from './scene/helpers'
import { prepareScene } from './scene/resources'
import type { Scene } from './scene/types'

const LOOKAHEAD = 1 * F
const METER_SAMPLES = 2048 // muestras que mira cada medidor (~43 ms a 48 kHz)
const MAX_RETRIES = 2
const RETRY_MS = 1200
const TICK_MS = 16
const NOTIFY_MS = 33
const DRIFT_PLAYING_S = 0.15
const DRIFT_PAUSED_S = 0.012

export interface PlayerSnapshot {
  time: number
  playing: boolean
  /** Medios que todavía no se pueden reproducir (proxy en preparación). */
  blocked: string[]
  /** Clips cuyo elemento falló al cargar. */
  errors: string[]
}

export interface PlayerSource {
  tracks: Track[]
  media: MediaItem[]
  urlFor: (mediaId: string) => string
  /** Versión del proyecto: solo cuando cambia se fuerza el reposicionamiento de los clips activos. */
  version: number
  /** Tabla 3D del color de un clip (float32 RGB; la genera el motor); null si no se pudo obtener. */
  lutFor?: (color: Record<string, unknown>) => Promise<Float32Array | null>
  /** Lienzo del proyecto (píxeles) y fotogramas por segundo: hacen falta para las transiciones y los efectos. */
  canvas?: { width: number; height: number }
  rate?: { num: number; den: number }
}

type Visual = HTMLVideoElement | HTMLImageElement | HTMLCanvasElement

interface Entry {
  clipId: string
  kind: 'video' | 'audio' | 'image' | 'scene'
  el: HTMLVideoElement | HTMLAudioElement | HTMLImageElement | HTMLCanvasElement
  gain?: GainNode
  source?: MediaElementAudioSourceNode
  /** Panorámica y ecualizador paramétrico (las mismas fórmulas que la exportación): source → eq… → panner → gain. */
  panner?: StereoPannerNode
  eq?: BiquadFilterNode[]
  eqKey?: string
  /** Pista a cuyo bus va la ganancia del clip. */
  trackId?: string
  /** Corrección de color con WebGL: dibuja el fotograma con la LUT del clip sobre un lienzo que sustituye al video. */
  grader?: ColorGrader
  colorKey?: string
  /** Efectos y máscara (plugins con shader): otro lienzo WebGL tras el color. */
  fx?: EffectChain
  /** Último clip y su zona de pantalla (para redibujar cuando llega un fotograma o un shader). */
  clip?: Clip
  visible?: boolean
  /** Gráficos: recursos cargados y el último fotograma dibujado. */
  scene?: { res: Resources; json: string; ready: boolean; animated: boolean; drawn: string }
  /** Fotogramas presentados por el video (requestVideoFrameCallback): dice si hay un fotograma nuevo que subir. */
  frames?: number
  /** Aspecto ya dibujado (A9-P5): mismo fotograma y mismos ajustes = se reutiliza el lienzo, sin subir la textura otra vez
   *  ni volver a sombrear. El reloj del visor va a 62,5 Hz y el video suele ir a 25–30 fps. */
  look?: { key: string; out: Visual }
}

export class TimelinePlayer {
  private tracks: Track[] = []
  private media = new Map<string, MediaItem>()
  private urlFor: PlayerSource['urlFor'] = () => ''
  private entries = new Map<string, Entry>()
  private ctx: AudioContext | null = null
  /** Mezclador: un bus por pista (panorámica de la pista → medidor) que va al medidor general → altavoces. */
  private buses = new Map<string, { panner: StereoPannerNode; meter: AnalyserNode }>()
  private masterMeter: AnalyserNode | null = null
  private meterBuf = new Float32Array(METER_SAMPLES)
  private t = 0
  private version = -1
  private playing = false
  private wallStart = 0
  private timeStart = 0
  private timer: number | null = null
  private lastNotify = 0
  private listeners = new Set<() => void>()
  private blocked: string[] = []
  private errors = new Set<string>()
  private retries = new Map<string, number>()
  private suspended = false
  private skip: [number, number][] = []
  private lutFor: PlayerSource['lutFor']
  private colorBypass = false
  private luts = new Map<string, Promise<Float32Array | null>>()
  private canvasSize = { width: 1920, height: 1080 }
  private transitions: TransitionInfo[] = []
  private spans = new Map<string, ClipTransitionSpan>()
  private trRenderers = new Map<number, TransitionRenderer>()
  private unsubscribePlugins: () => void
  private snapshot: PlayerSnapshot = { time: 0, playing: false, blocked: [], errors: [] }

  constructor(private stage: HTMLElement) {
    // Cuando llega la lista de plugins o un shader, se vuelve a dibujar el fotograma actual.
    this.unsubscribePlugins = pluginStore.subscribe(() => this.refresh(true))
    void pluginStore.load()
  }

  // ---- Estado observable (useSyncExternalStore) --------------------------------------------------
  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn)
    return () => this.listeners.delete(fn)
  }
  getSnapshot = (): PlayerSnapshot => this.snapshot

  private publish(force = false): void {
    const now = performance.now()
    if (!force && now - this.lastNotify < NOTIFY_MS) return
    this.lastNotify = now
    this.snapshot = { time: this.t, playing: this.playing, blocked: this.blocked, errors: [...this.errors] }
    this.listeners.forEach((fn) => fn())
  }

  get time(): number {
    return this.t
  }
  get isPlaying(): boolean {
    return this.playing
  }
  get end(): number {
    return this.tracks.reduce((e, tr) => tr.clips.reduce((m, c) => Math.max(m, c.timeline_start + c.duration), e), 0)
  }

  // ---- Control -----------------------------------------------------------------------------------
  setSource(src: PlayerSource): void {
    const changed = src.version !== this.version
    this.version = src.version
    this.tracks = src.tracks
    this.media = new Map(src.media.map((m) => [m.id, m]))
    this.urlFor = src.urlFor
    this.lutFor = src.lutFor
    if (src.canvas) this.canvasSize = src.canvas
    const rate = src.rate ?? { num: 30, den: 1 }
    this.transitions = findTransitions(src.tracks, Math.round((F * rate.den) / rate.num))
    this.spans = transitionSpans(this.transitions)
    if (this.t > this.end) this.t = this.end
    // Los avisos de progreso de tareas actualizan los medios sin cambiar el proyecto: no deben interrumpir la reproducción.
    this.refresh(changed)
    this.publish(true)
  }

  /** Antes/después: con true la vista previa muestra el video sin corrección de color. */
  setColorBypass(bypass: boolean): void {
    this.colorBypass = bypass
    this.refresh(true)
  }

  /** Tramos (flicks, ordenados) que la reproducción salta. Vacío = reproducción normal. */
  setSkipRanges(ranges: [number, number][]): void {
    this.skip = ranges
  }

  seek(t: number): void {
    this.t = Math.round(Math.max(0, Math.min(t, this.end)))
    if (this.playing) {
      this.wallStart = performance.now()
      this.timeStart = this.t
    }
    this.refresh(true)
    this.publish(true)
  }

  play(): void {
    if (this.end <= 0) return
    if (this.t >= this.end) this.t = 0
    this.ctx ??= typeof AudioContext === 'undefined' ? null : new AudioContext()
    void this.ctx?.resume()
    this.playing = true
    this.wallStart = performance.now()
    this.timeStart = this.t
    this.timer = window.setInterval(() => this.tick(), TICK_MS)
    this.refresh(true)
    this.publish(true)
  }

  pause(): void {
    if (!this.playing) return
    this.playing = false
    if (this.timer !== null) window.clearInterval(this.timer)
    this.timer = null
    this.refresh(true)
    this.publish(true)
  }

  toggle(): void {
    if (this.playing) this.pause()
    else this.play()
  }

  dispose(): void {
    this.pause()
    this.unsubscribePlugins()
    for (const id of [...this.entries.keys()]) this.drop(id)
    for (const r of this.trRenderers.values()) r.dispose()
    this.trRenderers.clear()
    void this.ctx?.close()
    this.ctx = null
    this.listeners.clear()
  }

  // ---- Interno -----------------------------------------------------------------------------------
  private tick(): void {
    const t = Math.round(this.timeStart + ((performance.now() - this.wallStart) / 1000) * F)
    const end = this.end
    if (t >= end) {
      this.t = end
      this.pause()
      return
    }
    const jump = skipTarget(this.skip, t)
    if (jump !== null) {
      // Previsualización de cortes propuestos: se salta el tramo como si ya estuviera quitado.
      this.seek(jump >= end ? end : jump)
      return
    }
    this.t = t
    this.refresh(false)
    this.publish(false)
  }

  private place(v: HTMLElement, row: number): void {
    Object.assign(v.style, {
      position: 'absolute', inset: '0', width: '100%', height: '100%', objectFit: 'contain', visibility: 'hidden',
    })
    v.style.zIndex = layerZ(row)
    this.stage.appendChild(v)
  }

  private ensure(clipId: string, kind: Entry['kind'], url: string, row: number): Entry {
    let entry = this.entries.get(clipId)
    if (entry) {
      // Al subir o bajar una pista, el elemento ya creado pasa a la capa de su fila nueva (el audio no tiene capa).
      if (entry.kind !== 'audio') restack([entry.el as HTMLElement, entry.grader?.canvas, entry.fx?.canvas], row)
      return entry
    }
    let el: Entry['el']
    if (kind === 'image') {
      el = document.createElement('img')
      el.src = url
    } else if (kind === 'scene') {
      el = document.createElement('canvas')
    } else {
      el = document.createElement(kind === 'video' ? 'video' : 'audio') as HTMLMediaElement
      // Solo el clip activo precarga a fondo: cada elemento mantiene una conexión abierta con el servicio local y el
      // navegador solo admite 6 por servidor (con un video de varios GB y varios clips, el resto —incluida la API— se
      // quedaba esperando y el visor fallaba).
      el.preload = 'metadata'
      el.src = url
      el.addEventListener('error', () => this.onMediaError(clipId))
      el.addEventListener('loadeddata', () => {
        this.retries.delete(clipId)
        if (this.errors.delete(clipId)) this.publish(true)
      })
    }
    if (kind !== 'audio') this.place(el as HTMLElement, row)
    entry = { clipId, kind, el }
    this.entries.set(clipId, entry)
    // Cada fotograma nuevo (al buscar, al cargar) vuelve a pasar por el color y los efectos.
    if (kind === 'video') {
      const redraw = () => this.redrawLook(entry!)
      el.addEventListener('seeked', redraw)
      el.addEventListener('loadeddata', redraw)
      countFrames(el as HTMLVideoElement, entry)
    } else if (kind === 'image') {
      el.addEventListener('load', () => this.redrawLook(entry!))
    }
    return entry
  }

  /** Un fallo del elemento suele ser pasajero (conexiones agotadas, archivo ocupado): se vuelve a crear hasta 2 veces
   *  antes de avisar al usuario. */
  private onMediaError(clipId: string): void {
    const tries = this.retries.get(clipId) ?? 0
    if (tries < MAX_RETRIES) {
      this.retries.set(clipId, tries + 1)
      window.setTimeout(() => {
        if (!this.entries.has(clipId)) return
        this.drop(clipId)
        this.refresh(true)
      }, RETRY_MS * (tries + 1))
      return
    }
    this.errors.add(clipId)
    const entry = this.entries.get(clipId)
    if (entry && (entry.kind === 'video' || entry.kind === 'audio')) {
      const d = describeMediaError(entry.el as HTMLMediaElement)
      const mediaId = entry.clip?.media_id ?? ''
      reportFailure({
        source: 'player',
        message: d.message,
        code: 'player.media_error',
        context: { ...d.context, clip: clipId, media: this.media.get(mediaId)?.path ?? mediaId, retries: tries, alive: this.entries.size, playing: this.playing },
      })
    }
    this.publish(true)
  }

  /** Libera todos los elementos de video y audio (y sus conexiones): se usa al salir de la vista del montaje. */
  suspend(): void {
    this.pause()
    this.suspended = true
    for (const id of [...this.entries.keys()]) this.drop(id)
    this.errors.clear()
    this.retries.clear()
    this.publish(true)
  }

  resume(): void {
    if (!this.suspended) return
    this.suspended = false
    this.refresh(true)
    this.publish(true)
  }

  // ---- Mover gráficos en el visor -------------------------------------------------------------------------------------

  private visibleScenes(): Entry[] {
    const z = (e: Entry) => Number((e.el as HTMLElement).style.zIndex || 0)
    return [...this.entries.values()].filter((e) => e.kind === 'scene' && e.visible).sort((a, b) => z(b) - z(a))
  }

  /** ¿Tiene este gráfico algo dibujado cerca de ese punto de la pantalla (±4 px)? */
  private sceneHit(e: Entry, clientX: number, clientY: number): boolean {
    const c = e.el as HTMLCanvasElement
    const r = c.getBoundingClientRect()
    if (!c.width || clientX < r.left || clientX >= r.right || clientY < r.top || clientY >= r.bottom) return false
    const px = Math.floor(((clientX - r.left) / r.width) * c.width)
    const py = Math.floor(((clientY - r.top) / r.height) * c.height)
    const data = c.getContext('2d')!.getImageData(Math.max(0, px - 4), Math.max(0, py - 4), 9, 9).data
    for (let i = 3; i < data.length; i += 4) if (data[i] > 24) return true
    return false
  }

  /** El gráfico visible de más arriba con algo dibujado cerca de ese punto de la pantalla (±4 px), o null. */
  sceneAt(clientX: number, clientY: number): string | null {
    for (const e of this.visibleScenes()) if (this.sceneHit(e, clientX, clientY)) return e.clipId
    return null
  }

  /** Todos los gráficos visibles con algo dibujado cerca de ese punto, de arriba abajo (etapa 7 original, C3). */
  scenesAt(clientX: number, clientY: number): string[] {
    return this.visibleScenes().filter((e) => this.sceneHit(e, clientX, clientY)).map((e) => e.clipId)
  }

  /** Rectángulo en pantalla de lo que dibuja un gráfico (para marcarlo al seleccionarlo), o null si no se ve. */
  sceneBounds(clipId: string): { left: number; top: number; width: number; height: number } | null {
    const e = this.entries.get(clipId)
    if (!e || e.kind !== 'scene' || !e.visible) return null
    const c = e.el as HTMLCanvasElement
    if (!c.width || !c.height) return null
    const data = c.getContext('2d')!.getImageData(0, 0, c.width, c.height).data
    let x0 = c.width, y0 = c.height, x1 = -1, y1 = -1
    const step = 2
    for (let y = 0; y < c.height; y += step) {
      for (let x = 0; x < c.width; x += step) {
        if (data[(y * c.width + x) * 4 + 3] > 24) {
          if (x < x0) x0 = x
          if (x > x1) x1 = x
          if (y < y0) y0 = y
          if (y > y1) y1 = y
        }
      }
    }
    if (x1 < 0) return null
    const r = c.getBoundingClientRect()
    const sx = r.width / c.width, sy = r.height / c.height
    return { left: r.left + x0 * sx, top: r.top + y0 * sy, width: (x1 - x0 + step) * sx, height: (y1 - y0 + step) * sy }
  }

  /** Desplaza en pantalla un clip mientras se arrastra, sin tocar el proyecto (0, 0 lo devuelve a su sitio). */
  nudge(clipId: string, dx: number, dy: number): void {
    const e = this.entries.get(clipId)
    if (!e) return
    for (const el of [e.el, e.grader?.canvas, e.fx?.canvas]) {
      if (el) (el as HTMLElement).style.translate = dx || dy ? `${dx}px ${dy}px` : ''
    }
  }

  private drop(clipId: string): void {
    const entry = this.entries.get(clipId)
    if (!entry) return
    if (entry.kind === 'video' || entry.kind === 'audio') {
      const m = entry.el as HTMLMediaElement
      m.pause()
      m.removeAttribute('src')
      m.load()
    }
    entry.source?.disconnect()
    entry.eq?.forEach((n) => n.disconnect())
    entry.panner?.disconnect()
    entry.gain?.disconnect()
    entry.grader?.dispose()
    entry.fx?.dispose()
    entry.el.remove()
    this.entries.delete(clipId)
  }

  /** Lienzo con el color aplicado (WebGL). Devuelve null si el clip no lleva color, si se compara el antes o si no hay
   *  WebGL2; entonces se usa el video tal cual. La LUT se pide al motor una vez por combinación de ajustes. */
  private graderFor(entry: Entry, clip: Clip): ColorGrader | null {
    const color = (clip.params as Record<string, unknown> | undefined)?.color
    if (this.colorBypass || !isGraded(color) || !this.lutFor) return null
    if (!entry.grader) {
      const g = new ColorGrader()
      if (!g.available) return null
      Object.assign(g.canvas.style, {
        position: 'absolute', inset: '0', width: '100%', height: '100%', objectFit: 'contain', visibility: 'hidden',
        zIndex: (entry.el as HTMLElement).style.zIndex,
      })
      this.stage.appendChild(g.canvas)
      entry.grader = g
    }
    const key = JSON.stringify(color)
    if (entry.colorKey !== key) {
      entry.colorKey = key
      let pending = this.luts.get(key)
      if (!pending) {
        pending = this.lutFor(color)
        this.luts.set(key, pending)
        if (this.luts.size > 64) this.luts.delete(this.luts.keys().next().value as string)
      }
      void pending.then((data) => {
        if (data && entry.colorKey === key && entry.grader) {
          entry.grader.setLut(data)
          this.redrawLook(entry)
        }
      })
    }
    return entry.grader.ready ? entry.grader : null
  }

  /** Efectos y máscara del clip sobre `source`. Devuelve el lienzo de salida o null si no hay nada que aplicar o aún no
   *  están listos los shaders (se vuelve a intentar cuando llegan). */
  private fxFor(entry: Entry, clip: Clip, source: Visual): EffectChain | null {
    const params = (clip.params ?? {}) as Record<string, unknown>
    const items = ((params.effects as { plugin: string; params?: Record<string, unknown>; enabled?: boolean }[] | undefined) ?? []).filter(
      (e) => e.enabled !== false,
    )
    const mask = (params.mask as MaskDef | undefined) ?? null
    if (items.length === 0 && !mask) return null
    const defs: EffectDef[] = []
    for (const item of items) {
      const info = pluginStore.get(item.plugin)
      const shader = pluginStore.shader(item.plugin)
      if (!info || shader === null) return null
      defs.push({ id: item.plugin, shader, schema: (info.config_schema ?? {}) as EffectDef['schema'], params: item.params ?? {} })
    }
    if (!entry.fx) {
      const fx = new EffectChain()
      if (!fx.available) return null
      Object.assign(fx.canvas.style, {
        position: 'absolute', inset: '0', width: '100%', height: '100%', objectFit: 'contain', visibility: 'hidden',
        zIndex: (entry.el as HTMLElement).style.zIndex,
      })
      this.stage.appendChild(fx.canvas)
      entry.fx = fx
    }
    const [sw, sh] = sourceSize(source)
    if (!sw || !sh) return null
    const fitted = fittedSize(sw, sh, this.canvasSize.width, this.canvasSize.height)
    return entry.fx.draw(source as HTMLVideoElement, defs, mask, fitted) ? entry.fx : null
  }

  /** Pasa el fotograma actual del clip por el color y los efectos y devuelve lo que se muestra. Si ni el fotograma ni los
   *  ajustes cambiaron desde el último dibujo completo, devuelve el mismo lienzo sin volver a dibujar (A9-P5). */
  private updateLook(entry: Entry, clip: Clip, force = false): Visual {
    const base = entry.el as Visual
    const params = (clip.params ?? {}) as Record<string, unknown>
    const media = entry.kind === 'video' ? (entry.el as HTMLVideoElement) : null
    const key = lookKey(media && { time: media.currentTime, paused: media.paused, frames: entry.frames }, params, this.colorBypass, this.canvasSize)
    if (!force && entry.look && entry.look.key === key) return entry.look.out
    const graded = this.graderFor(entry, clip)
    let source: Visual = base
    const colored = !!graded && graded.draw(base as HTMLVideoElement | HTMLImageElement)
    if (colored) source = graded!.canvas
    const fx = this.fxFor(entry, clip, source)
    const out = fx ? fx.canvas : source
    // Solo se recuerda un dibujo completo: si la LUT o un shader aún no han llegado, se vuelve a intentar.
    const wantColor = !this.colorBypass && isGraded(params.color)
    const wantFx = (Array.isArray(params.effects) && params.effects.some((e) => (e as { enabled?: boolean }).enabled !== false)) || !!params.mask
    entry.look = (!wantColor || colored) && (!wantFx || !!fx) ? { key, out } : undefined
    return out
  }

  /** Llega un fotograma nuevo (al buscar o cargar): se vuelve a pasar por el color y los efectos sin tocar la reproducción. */
  private redrawLook(entry: Entry): void {
    if (!entry.clip || (entry.kind !== 'video' && entry.kind !== 'image') || !this.entries.has(entry.clipId)) return
    this.show(entry, this.updateLook(entry, entry.clip, true), entry.visible ?? false, entry.clip, this.t)
    this.drawTransitions(this.t)
  }

  /** Muestra solo `display` de entre los lienzos del clip y le aplica el estilo (opacidad, escala, zoom, posición). */
  private show(entry: Entry, display: Visual, visible: boolean, clip: Clip, t: number): void {
    entry.visible = visible
    // Tamaño de la imagen ajustada al lienzo (fracción): el anclaje y el recorte son relativos a la imagen, no al lienzo.
    const { width: W, height: H } = this.canvasSize
    const [sw, sh] = sourceSize(entry.el as HTMLVideoElement | HTMLImageElement | HTMLCanvasElement)
    const [fw, fh] = sw && sh && W && H ? fittedSize(sw, sh, W, H) : [W, H]
    const style = visualStyle(clip, t, W && H ? { w: fw / W, h: fh / H } : undefined)
    const all: (HTMLElement | undefined)[] = [entry.el as HTMLElement, entry.grader?.canvas, entry.fx?.canvas]
    for (const el of all) {
      if (!el) continue
      el.style.visibility = visible && el === display ? 'visible' : 'hidden'
      el.style.opacity = String(style.opacity)
      el.style.mixBlendMode = blendCss(clip)
      el.style.transform = style.transform
      el.style.transformOrigin = style.origin ?? ''
      el.style.clipPath = style.clipPath ?? ''
    }
  }

  private attachGain(entry: Entry): void {
    if (!this.ctx || entry.kind === 'image' || entry.kind === 'scene' || entry.gain) return
    try {
      const source = this.ctx.createMediaElementSource(entry.el as HTMLMediaElement)
      const gain = this.ctx.createGain()
      const panner = this.ctx.createStereoPanner()
      source.connect(panner).connect(gain) // la salida se conecta al bus de su pista (updateAudio)
      entry.source = source
      entry.panner = panner
      entry.gain = gain
      entry.eqKey = '[]'
      ;(entry.el as HTMLMediaElement).volume = 1
    } catch {
      /* ya conectado o sin permiso: se usa el volumen del elemento */
    }
  }

  /** Panorámica y bandas del ecualizador del clip; la cadena de filtros solo se rehace cuando cambian las bandas. */
  private bus(track: Track): { panner: StereoPannerNode; meter: AnalyserNode } {
    const ctx = this.ctx!
    if (!this.masterMeter) {
      this.masterMeter = ctx.createAnalyser()
      this.masterMeter.fftSize = METER_SAMPLES
      this.masterMeter.connect(ctx.destination)
    }
    let bus = this.buses.get(track.id)
    if (!bus) {
      const panner = ctx.createStereoPanner()
      const meter = ctx.createAnalyser()
      meter.fftSize = METER_SAMPLES
      panner.connect(meter).connect(this.masterMeter)
      bus = { panner, meter }
      this.buses.set(track.id, bus)
    }
    bus.panner.pan.value = track.pan ?? 0
    return bus
  }

  /** Pico (lineal, 0–1 o más si satura) de los últimos ~40 ms de cada pista y de la salida general, para los medidores. */
  audioLevels(): { tracks: Record<string, number>; master: number } {
    const peak = (a: AnalyserNode | null | undefined) => {
      if (!a) return 0
      a.getFloatTimeDomainData(this.meterBuf)
      let m = 0
      for (const v of this.meterBuf) m = Math.max(m, Math.abs(v))
      return m
    }
    const tracks: Record<string, number> = {}
    for (const [id, bus] of this.buses) tracks[id] = peak(bus.meter)
    return { tracks, master: peak(this.masterMeter) }
  }

  private updateAudio(entry: Entry, clip: Clip, track: Track): void {
    if (!this.ctx || !entry.source || !entry.panner || !entry.gain) return
    if (entry.trackId !== track.id) {
      entry.gain.disconnect()
      entry.gain.connect(this.bus(track).panner)
      entry.trackId = track.id
    } else this.bus(track)
    const params = (clip.params ?? {}) as { pan?: number; eq_bands?: { type: 'peak' | 'lowshelf' | 'highshelf'; freq: number; gain: number; q: number }[] }
    entry.panner.pan.value = params.pan ?? 0
    const bands = (params.eq_bands ?? []).filter((b) => b.gain !== 0)
    const key = JSON.stringify(bands)
    if (key === entry.eqKey) return
    entry.eqKey = key
    entry.source.disconnect()
    entry.eq?.forEach((n) => n.disconnect())
    entry.eq = bands.map((b) => {
      const n = this.ctx!.createBiquadFilter()
      n.type = b.type === 'peak' ? 'peaking' : b.type
      n.frequency.value = b.freq
      n.gain.value = b.gain
      n.Q.value = b.q
      return n
    })
    let node: AudioNode = entry.source
    for (const n of entry.eq) node = node.connect(n)
    node.connect(entry.panner)
  }

  /** Clips activos en [t, t + lookahead), contando lo que cada clip se extiende para una transición. */
  private nearClips(t: number): { track: Track; clip: Clip; row: number }[] {
    const out: { track: Track; clip: Clip; row: number }[] = []
    this.tracks.forEach((track, row) => {
      for (const clip of track.clips) {
        const span = this.spans.get(clip.id)
        const start = clip.timeline_start - (span?.pre ?? 0)
        const end = clip.timeline_start + clip.duration + (span?.post ?? 0)
        if (start < t + LOOKAHEAD && end > t) out.push({ track, clip, row })
      }
    })
    return out
  }

  private refreshScene(entry: Entry, clip: Clip, track: Track, t: number): void {
    const canvas = entry.el as HTMLCanvasElement
    const scene = clip.scene as unknown as Scene
    const W = Math.max(2, this.stage.clientWidth)
    const H = Math.max(2, this.stage.clientHeight)
    const json = JSON.stringify(scene)
    if (!entry.scene || entry.scene.json !== json) {
      const res: Resources = { images: new Map() }
      const state = { res, json, ready: false, animated: isAnimated(scene), drawn: '' }
      entry.scene = state
      void prepareScene(scene, res).then(() => {
        if (entry.scene === state) {
          state.ready = true
          state.drawn = ''
          this.refresh(true)
        }
      })
    }
    const state = entry.scene
    const active = clip.timeline_start <= t && t < clip.timeline_start + clip.duration
    const sceneTime = (clip.source_in ?? 0) + (t - clip.timeline_start)
    const key = `${W}x${H}:${state.animated ? sceneTime : 0}:${state.ready}`
    if (active && state.drawn !== key) {
      if (canvas.width !== W || canvas.height !== H) {
        canvas.width = W
        canvas.height = H
      }
      drawScene(canvas.getContext('2d')!, scene, sceneTime, W, H, state.res)
      state.drawn = key
    }
    this.show(entry, canvas, active && !track.hidden, clip, t)
  }

  private refresh(force: boolean): void {
    if (this.suspended) return
    const t = this.t
    const solo = anySolo(this.tracks)
    const wanted = new Set<string>()
    const blocked = new Set<string>()

    for (const { track, clip, row } of this.nearClips(t)) {
      if (track.kind === 'graphics') {
        if (!clip.scene) continue
        const entry = this.ensure(clip.id, 'scene', '', row)
        entry.clip = clip
        wanted.add(clip.id)
        this.refreshScene(entry, clip, track, t)
        continue
      }
      const media = this.media.get(clip.media_id ?? '')
      if (!media) continue
      const onVideoTrack = track.kind === 'video'
      // En una pista de audio, un vídeo aporta solo su sonido (audio separado de su clip de vídeo).
      if (!onVideoTrack && media.kind !== 'audio' && media.kind !== 'video') continue
      if (!media.playable) {
        blocked.add(media.id)
        continue
      }
      const kind: Entry['kind'] = media.kind === 'image' ? 'image' : onVideoTrack ? 'video' : 'audio'
      const entry = this.ensure(clip.id, kind, this.urlFor(media.id), row)
      entry.clip = clip
      wanted.add(clip.id)
      const span = this.spans.get(clip.id)
      const start = clip.timeline_start
      const end = start + clip.duration
      // El clip sigue sonando y decodificándose un poco más allá de sus bordes mientras dura una transición.
      const active = start - (span?.pre ?? 0) <= t && t < end + (span?.post ?? 0)
      const visible = start + (span?.lead ?? 0) <= t && t < end - (span?.tail ?? 0) && !track.hidden

      if (entry.kind === 'image') {
        const display = active ? this.updateLook(entry, clip) : (entry.el as Visual)
        this.show(entry, display, visible, clip, t)
        continue
      }

      const el = entry.el as HTMLMediaElement
      this.attachGain(entry)
      this.updateAudio(entry, clip, track)
      const speed = clipSpeed(clip)
      if (active) {
        if (el.preload !== 'auto') el.preload = 'auto'
        const want = Math.max(0, mediaSeconds(clip, t))
        const drift = Math.abs(el.currentTime - want)
        const tolerance = this.playing ? DRIFT_PLAYING_S : DRIFT_PAUSED_S
        if (speed > 0) {
          // La reproducción a otra velocidad conserva el tono (preservesPitch) y el reloj maestro corrige la deriva.
          const rate = Math.min(16, Math.max(0.0625, speed))
          if (el.playbackRate !== rate) el.playbackRate = rate
          el.preservesPitch = true
        }
        if ((force || drift > tolerance) && !(el.seeking && !force)) el.currentTime = want
        if (speed === 0) {
          // Fotograma congelado: la imagen queda quieta y no suena.
          if (!el.paused) el.pause()
        } else {
          if (this.playing && el.paused) void el.play().catch(() => this.errors.add(clip.id))
          if (!this.playing && !el.paused) el.pause()
        }
        const g = speed === 0 ? 0 : audioGain(track, clip, t, solo, span)
        if (entry.gain) entry.gain.gain.value = g
        else el.volume = Math.min(1, g)
        if (entry.kind === 'video') this.show(entry, this.updateLook(entry, clip), visible, clip, t)
      } else {
        // Clip que entra pronto: se deja en pausa en su primer fotograma, listo para empezar sin salto.
        if (!el.paused) el.pause()
        const first = ((clip.source_in ?? 0) - (span?.pre ?? 0) * clipSpeed(clip)) / F
        const startAt = Math.max(0, first)
        if (!el.seeking && Math.abs(el.currentTime - startAt) > 0.05) el.currentTime = startAt
        if (entry.kind === 'video') this.show(entry, entry.el as Visual, false, clip, t)
      }
    }

    for (const id of [...this.entries.keys()]) if (!wanted.has(id)) this.drop(id)
    this.drawTransitions(t)
    const list = [...blocked].sort()
    if (list.join() !== this.blocked.join()) {
      this.blocked = list
      this.publish(true)
    }
  }

  /** Lienzos de las transiciones: visibles solo mientras `t` cae en su ventana. */
  private drawTransitions(t: number): void {
    const active = transitionAt(this.transitions, t)
    for (const [row, r] of this.trRenderers) {
      if (!active || active.tr.row !== row) r.canvas.style.visibility = 'hidden'
    }
    if (!active) return
    const { tr, progress } = active
    const a = this.entries.get(tr.prev.id)
    const b = this.entries.get(tr.clip.id)
    const info = pluginStore.get(tr.plugin)
    const shader = pluginStore.shader(tr.plugin)
    if (!a || !b || !info || shader === null) return
    let r = this.trRenderers.get(tr.row)
    if (!r) {
      r = new TransitionRenderer()
      if (!r.available) return
      Object.assign(r.canvas.style, { position: 'absolute', inset: '0', width: '100%', height: '100%', visibility: 'hidden' })
      r.canvas.style.zIndex = String(1000 - tr.row)
      this.stage.appendChild(r.canvas)
      this.trRenderers.set(tr.row, r)
    }
    const source = (e: Entry): Visual => (e.fx?.canvas ?? (e.grader?.ready ? e.grader.canvas : null) ?? (e.el as Visual))
    const size: [number, number] = [Math.max(2, this.stage.clientWidth), Math.max(2, this.stage.clientHeight)]
    const ok = r.draw(
      source(a), source(b), progress,
      { id: tr.plugin, shader, schema: (info.config_schema ?? {}) as EffectDef['schema'], params: tr.params },
      size,
    )
    r.canvas.style.visibility = ok ? 'visible' : 'hidden'
  }
}

/** Cuenta los fotogramas que el video presenta (Chromium: requestVideoFrameCallback). Sin esa función, `frames` queda sin
 *  definir y la clave usa el tiempo del video, como antes. */
function countFrames(video: HTMLVideoElement, entry: Entry): void {
  const rvfc = (video as HTMLVideoElement & { requestVideoFrameCallback?: (cb: () => void) => number }).requestVideoFrameCallback
  if (typeof rvfc !== 'function') return
  entry.frames = 0
  const next = () => {
    entry.frames = (entry.frames ?? 0) + 1
    if (video.isConnected) rvfc.call(video, next)
  }
  rvfc.call(video, next)
}

/** Lo que decide el aspecto de un clip en un instante: el fotograma que se ve y los ajustes de color, efectos y máscara. */
export function lookKey(
  video: { time: number; paused: boolean; frames?: number } | null,
  params: Record<string, unknown>,
  bypass: boolean,
  canvas: { width: number; height: number },
): string {
  // Imagen: siempre la misma. Video reproduciendo: el número de fotograma presentado; en pausa (o sin contador), su tiempo.
  const frame = !video ? 'img' : !video.paused && video.frames !== undefined ? `f${video.frames}` : `t${video.time}`
  return JSON.stringify([frame, bypass, canvas.width, canvas.height, params.color ?? null, params.effects ?? null, params.mask ?? null])
}
