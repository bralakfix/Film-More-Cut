// Vista previa de subtítulos con libass (JASSUB, WebAssembly): el MISMO motor y el mismo archivo ASS que la
// exportación, así que el estilo, los saltos de línea y el resaltado coinciden con el video final.
import JASSUB from 'jassub'
import modernWasmUrl from 'jassub/dist/wasm/jassub-worker-modern.wasm?url'
import wasmUrl from 'jassub/dist/wasm/jassub-worker.wasm?url'
import workerUrl from './subtitleWorker?worker&url'
import { fontUrl } from '../api/client'
import type { FontFamily } from '../api/types'
import { reportFailure } from '../shared/diagnostics'

const EMPTY_ASS =
  '[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n\n[V4+ Styles]\n' +
  'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, ' +
  'Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n' +
  'Style: Default,Arial,48,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,1\n\n' +
  '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'

export class SubtitleOverlay {
  readonly canvas: HTMLCanvasElement
  private jassub: JASSUB | null = null
  private ready: Promise<void> | null = null
  private loadedFonts = new Set<string>()
  private width = 1920
  private height = 1080
  private lastTime = 0
  private visible = true
  private failed: string | null = null
  private renderFailed = false

  constructor(host: HTMLElement) {
    this.canvas = document.createElement('canvas')
    Object.assign(this.canvas.style, {
      position: 'absolute', inset: '0', width: '100%', height: '100%', pointerEvents: 'none', zIndex: '2000',
    })
    host.appendChild(this.canvas)
  }

  /** Mensaje si libass no pudo iniciarse (la edición y la exportación no dependen de la vista previa). */
  get error(): string | null {
    return this.failed
  }

  private start(): Promise<void> {
    if (this.ready) return this.ready
    this.ready = (async () => {
      let jassub: JASSUB | null = null
      try {
        jassub = new JASSUB({
          canvas: this.canvas,
          subContent: EMPTY_ASS,
          workerUrl,
          wasmUrl,
          modernWasmUrl,
          queryFonts: false, // sin consultas a Internet: solo las fuentes incluidas
        })
        await jassub.ready
        // Solo se publica cuando el trabajador está listo: antes, `render` llamaba a JASSUB sin su dibujante y
        // fallaba con «reading '_resizeCanvas'» (logs/fallos.jsonl, 26 y 27 de octubre).
        this.jassub = jassub
      } catch (e) {
        this.failed = e instanceof Error ? e.message : String(e)
        void jassub?.destroy().catch(() => undefined)
      }
    })()
    return this.ready
  }

  async setFonts(fonts: FontFamily[], family: string): Promise<void> {
    await this.start()
    if (!this.jassub) return
    const fam = fonts.find((f) => f.family === family)
    if (!fam) return
    const urls = fam.styles.map((s) => fontUrl(fam.family, s)).filter((u) => !this.loadedFonts.has(u))
    if (urls.length === 0) return
    urls.forEach((u) => this.loadedFonts.add(u))
    await this.jassub.renderer.addFonts(urls)
  }

  /** Sustituye el contenido ASS. `width`/`height` son la resolución del lienzo del proyecto (PlayRes del ASS). */
  async setContent(ass: string | null, width: number, height: number): Promise<void> {
    await this.start()
    if (!this.jassub) return
    this.width = width
    this.height = height
    await this.jassub.renderer.setTrack(ass ?? EMPTY_ASS)
    await this.render(this.lastTime)
  }

  setVisible(visible: boolean): void {
    this.visible = visible
    this.canvas.style.display = visible ? 'block' : 'none'
  }

  /** Dibuja los subtítulos del instante `seconds` del montaje. */
  async render(seconds: number): Promise<void> {
    this.lastTime = seconds
    if (!this.jassub || !this.visible || this.jassub.busy) return
    try {
      await this.jassub.manualRender({
        expectedDisplayTime: performance.now(),
        width: this.width,
        height: this.height,
        mediaTime: seconds,
      })
    } catch (e) {
      // libass dibuja a cada fotograma: un fallo pasajero no debe ser una promesa rechazada sin controlar por cada
      // fotograma. Se registra una vez (con el contexto) y la vista previa de subtítulos sigue intentándolo.
      if (!this.renderFailed) {
        this.renderFailed = true
        reportFailure({
          source: 'ui',
          message: `Los subtítulos no se pudieron dibujar: ${e instanceof Error ? e.message : String(e)}`,
          code: 'ui.subtitles_render',
          stack: e instanceof Error ? e.stack : undefined,
          context: { width: this.width, height: this.height, seconds },
        })
      }
    }
  }

  async dispose(): Promise<void> {
    await this.jassub?.destroy().catch(() => undefined)
    this.jassub = null
    this.canvas.remove()
  }
}
