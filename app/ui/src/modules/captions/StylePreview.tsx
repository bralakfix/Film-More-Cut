// Vista previa del estilo en borrador (etapa 8 original del plan A–H, F): una muestra dibujada con libass (JASSUB) a
// partir del MISMO `to_ass` que la exportación, con el lienzo del proyecto. Es independiente del visor principal: su
// propio trabajador, su propio lienzo y su propio reloj (un bucle corto para ver el resaltado y las animaciones).
import { useEffect, useMemo, useRef, useState } from 'react'
import { post } from '../../api/client'
import type { CaptionStyle, FontFamily } from '../../api/types'
import { SubtitleOverlay } from '../../render/subtitleOverlay'
import { latestOnly } from './styleDraft'

/** Alto máximo de la muestra (px): en un proyecto vertical, la caja se estrecha para conservar la proporción. */
const MAX_PREVIEW_H = 260

interface PreviewAss {
  ass: string
  width: number
  height: number
  loop_seconds: number
}

/** Tamaño en el que se dibuja la muestra: el de la caja en pantalla (por la densidad de píxeles), no el del proyecto.
 *  libass escala el ASS a ese tamaño, así que el reparto y las proporciones son los del proyecto. */
function renderSize(box: HTMLElement): { w: number; h: number } {
  const r = box.getBoundingClientRect()
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  return { w: Math.max(2, Math.round(r.width * dpr)), h: Math.max(2, Math.round(r.height * dpr)) }
}

export function StylePreview({ style, text, fonts, aspect }: { style: CaptionStyle; text: string; fonts: FontFamily[]; aspect: number }) {
  const box = useRef<HTMLDivElement>(null)
  const overlay = useRef<SubtitleOverlay | null>(null)
  const loop = useRef(3.2)
  const [error, setError] = useState<string | null>(null)
  const [updateMs, setUpdateMs] = useState<number | null>(null)

  // Una sola instancia mientras la vista previa está montada; se libera (trabajador incluido) al desmontarla.
  useEffect(() => {
    const o = new SubtitleOverlay(box.current!)
    overlay.current = o
    return () => {
      overlay.current = null
      void o.dispose()
    }
  }, [])

  // Pedir el ASS de la muestra: una petición en curso como mucho y siempre gana la última.
  const runner = useMemo(
    () =>
      latestOnly(
        async (arg: { style: CaptionStyle; text: string; t0: number }) => {
          const r = await post<PreviewAss>('/api/captions/ass-preview', { style: arg.style, text: arg.text })
          const o = overlay.current
          if (!o || !box.current) return r
          await o.setFonts(fonts, arg.style.font)
          const { w, h } = renderSize(box.current)
          await o.setContent(r.ass, w, h)
          return r
        },
        (r, arg) => {
          loop.current = r.loop_seconds
          setError(overlay.current?.error ?? null)
          setUpdateMs(Math.round(performance.now() - arg.t0))
        },
        (e) => setError(e instanceof Error ? e.message : String(e)),
      ),
    [fonts],
  )
  useEffect(() => () => runner.cancel(), [runner])
  useEffect(() => {
    runner.request({ style, text, t0: performance.now() })
  }, [runner, style, text])

  // El bucle de la muestra: su propio reloj, a ~30 fotogramas por segundo y parado si la ventana no se ve.
  useEffect(() => {
    let raf = 0
    let last = 0
    const start = performance.now()
    const tick = (now: number) => {
      raf = requestAnimationFrame(tick)
      if (document.hidden || now - last < 33) return
      last = now
      void overlay.current?.render(((now - start) / 1000) % loop.current)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [])

  return (
    <figure className="style-preview">
      <div ref={box} className="style-preview-box" style={{ aspectRatio: String(aspect), width: `min(100%, ${Math.round(MAX_PREVIEW_H * aspect)}px)` }} data-testid="style-preview" data-update-ms={updateMs ?? ''} />
      <figcaption className="muted small">
        Muestra con el estilo en borrador, dibujada igual que al exportar. El visor no cambia hasta que pulses «Aplicar».
      </figcaption>
      {error && (
        <p className="warn-text small" role="alert">
          La vista previa no está disponible: {error}
        </p>
      )}
    </figure>
  )
}
