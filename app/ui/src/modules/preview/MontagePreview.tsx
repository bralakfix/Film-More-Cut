import { useEffect, useRef, useState } from 'react'
import { Camera, ChevronLeft, ChevronRight, Clapperboard, Pause, Play, SkipBack, SkipForward } from 'lucide-react'
import { bridge, post } from '../../api/client'
import { SubtitleOverlay } from '../../render/subtitleOverlay'
import { fileName } from '../../shared/media'
import { FLICKS_PER_SECOND, formatTimecode } from '../../shared/timebase'
import { useProject } from '../../state/project'
import { frameLength, snapFrame, timelineEnd } from '../timeline/math'
import { useEditor, usePlayerSnapshot } from '../editor/EditorContext'
import { selectionSpan } from '../export/range'
import { MoveLayer } from './MoveLayer'
import { gapsSummary, previewGaps } from './previewGaps'
import { pluginStore } from '../../render/pluginStore'
import { ContextMenu, type MenuEntry } from '../../shared/ContextMenu'

/** Vista previa del montaje: lienzo con la relación de aspecto del proyecto y controles de reproducción. */
export function MontagePreview({ setStage }: { setStage: (el: HTMLDivElement | null) => void }) {
  const { project, setError, jobs } = useProject()
  const ed = useEditor()
  const [renderMenu, setRenderMenu] = useState<{ x: number; y: number } | null>(null)
  const [rendering, setRendering] = useState<{ id: string; key: string; range: [number, number]; version: number } | null>(null)
  const renderJob = rendering ? jobs.find((j) => j.id === rendering.id) : undefined
  useEffect(() => {
    if (!rendering || !renderJob) return
    if (renderJob.status === 'done') {
      ed.showPreviewRender({ key: rendering.key, range: rendering.range, version: rendering.version })
      setRendering(null)
    } else if (renderJob.status === 'failed' || renderJob.status === 'cancelled') {
      if (renderJob.status === 'failed') setError(renderJob.error?.user_message ?? 'No se pudo renderizar la vista previa.')
      setRendering(null)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [renderJob?.status])
  const renderRange = async (start: number, end: number) => {
    setRenderMenu(null)
    setError(null)
    const version = project?.version ?? 0
    try {
      const r = await post<{ key: string; cached: boolean; job_id: string | null; range: [number, number] }>('/api/project/preview-render', { start, end })
      if (r.cached || !r.job_id) ed.showPreviewRender({ key: r.key, range: r.range, version })
      else setRendering({ id: r.job_id, key: r.key, range: r.range, version })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState<string | null>(null)
  const snapshot = usePlayerSnapshot(ed.player)
  const gaps = previewGaps(ed.tracks, snapshot.time, (id) => pluginStore.get(id))
  const area = useRef<HTMLDivElement>(null)
  const frame = useRef<HTMLDivElement>(null)
  const overlay = useRef<SubtitleOverlay | null>(null)
  const [overlayError, setOverlayError] = useState<string | null>(null)
  const [box, setBox] = useState({ w: 0, h: 0 })
  const { width, height } = project!.document.settings
  const { assText, fonts, showSubtitles } = ed
  const fontFamily = ed.captions?.style.font

  // Subtítulos con libass (el mismo motor y el mismo ASS que la exportación). El trabajador y el WebAssembly solo se
  // cargan cuando existe algún subtítulo visible.
  useEffect(() => {
    if (!assText || !frame.current) return
    if (!overlay.current) overlay.current = new SubtitleOverlay(frame.current)
    const o = overlay.current
    let alive = true
    void (async () => {
      if (fontFamily) await o.setFonts(fonts, fontFamily)
      await o.setContent(assText, width, height)
      if (alive) setOverlayError(o.error)
    })()
    return () => {
      alive = false
    }
  }, [assText, fonts, fontFamily, width, height])
  useEffect(() => {
    overlay.current?.setVisible(showSubtitles)
  }, [showSubtitles, assText])
  useEffect(() => {
    void overlay.current?.render(snapshot.time / FLICKS_PER_SECOND)
  }, [snapshot.time, assText])
  useEffect(
    () => () => {
      void overlay.current?.dispose()
      overlay.current = null
    },
    [],
  )

  // El lienzo se ajusta al área disponible conservando la relación de aspecto del proyecto.
  useEffect(() => {
    const el = area.current
    if (!el) return
    const fit = () => {
      const scale = Math.min(el.clientWidth / width, el.clientHeight / height)
      setBox({ w: Math.max(0, Math.floor(width * scale)), h: Math.max(0, Math.floor(height * scale)) })
    }
    const ro = new ResizeObserver(fit)
    ro.observe(el)
    fit()
    return () => ro.disconnect()
  }, [width, height])

  const end = timelineEnd(ed.tracks)
  const saveFrame = async () => {
    setSaving(true)
    setError(null)
    try {
      const time = Math.min(snapFrame(snapshot.time, ed.rate), Math.max(0, end - frameLength(ed.rate)))  // al final: el último
      const r = await post<{ path: string }>('/api/project/frame', { time, captions: ed.showSubtitles })
      setSaved(r.path)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }
  const names = snapshot.blocked.map((id) => {
    const m = ed.mediaById.get(id)
    return m ? fileName(m.path) : id
  })
  const failed = snapshot.errors
    .map((cid) => ed.tracks.flatMap((t) => t.clips).find((c) => c.id === cid))
    .filter(Boolean)
    .map((c) => {
      const m = ed.mediaById.get(c!.media_id ?? '')
      return m ? fileName(m.path) : 'un clip'
    })

  return (
    <div className="montage">
      <div className="montage-area" ref={area}>
        <div className="montage-frame" ref={frame} style={{ width: box.w, height: box.h }}>
          <div className="montage-stage" ref={setStage} />
          {end === 0 && <div className="montage-empty muted">El montaje está vacío.</div>}
          {end > 0 && !ed.eyedropper && <MoveLayer width={width} height={height} subtitleCanvas={() => overlay.current?.canvas ?? null} />}
          {ed.eyedropper && (
            <div
              className="eyedropper-layer"
              title="Haz clic en algo que deba ser gris o blanco"
              onClick={(e) => {
                const r = e.currentTarget.getBoundingClientRect()
                ed.eyedropper?.({ px: e.clientX - r.left, py: e.clientY - r.top, box: { w: r.width, h: r.height } })
              }}
            />
          )}
          {ed.colorBypass && <div className="bypass-badge">Sin color (antes)</div>}
          {(ed.compoundApprox || gaps.length > 0) && (
            <div className="preview-notes">
              {ed.compoundApprox && (
                <div className="preview-note" role="note"
                  title="El visor despliega los clips compuestos y no muestra su color, efectos, máscara, recorte, fundidos ni keyframes propios, ni recorta lo que sale del cuadro de su secuencia. Al exportar y con «Renderizar» se ve exacto.">
                  Clip compuesto: vista previa aproximada (exacta con «Renderizar»)
                </div>
              )}
              {gaps.length > 0 && (
                <div className="preview-note" role="note" data-testid="preview-gaps"
                  title={`En este punto, el visor no muestra exactamente: ${gaps.join('; ')}. Al exportar y con «Renderizar» se ve y se oye exacto.`}>
                  Vista previa aproximada: {gapsSummary(gaps)}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
      {names.length > 0 && (
        <div className="banner small" role="status">
          Preparando una copia ligera para reproducir: {names.join(', ')}. Mientras tanto no se verá en la vista previa
          (la exportación usa el original).
        </div>
      )}
      {overlayError && (
        <div className="banner small" role="status">
          La vista previa de subtítulos no pudo iniciar libass ({overlayError}). La edición y la exportación no se ven afectadas.
        </div>
      )}
      {failed.length > 0 && (
        <div className="banner error small" role="alert">
          El visor no pudo reproducir: {[...new Set(failed)].join(', ')}.
        </div>
      )}
      <div className="transport">
        <button className="btn-icon" onClick={() => ed.actions.seek(0)} title="Ir al inicio (Inicio)" aria-label="Ir al inicio">
          <SkipBack size={16} aria-hidden />
        </button>
        <button className="btn-icon" onClick={() => ed.actions.stepFrames(-1)} title="Fotograma anterior (←)" aria-label="Fotograma anterior">
          <ChevronLeft size={16} aria-hidden />
        </button>
        <button className="primary play btn-icon" onClick={() => ed.player?.toggle()} disabled={end === 0} title="Reproducir / pausar (Espacio)"
          aria-label={snapshot.playing ? 'Pausar' : 'Reproducir'}>
          {snapshot.playing ? <Pause size={16} aria-hidden /> : <Play size={16} aria-hidden />}
        </button>
        <button className="btn-icon" onClick={() => ed.actions.stepFrames(1)} title="Fotograma siguiente (→)" aria-label="Fotograma siguiente">
          <ChevronRight size={16} aria-hidden />
        </button>
        <button className="btn-icon" onClick={() => ed.actions.seek(end)} title="Ir al final (Fin)" aria-label="Ir al final">
          <SkipForward size={16} aria-hidden />
        </button>
        <span className="timecodes">
          <span className="timecode" aria-label="Tiempo actual">
            {formatTimecode(snapshot.time, ed.rate)}
          </span>
          <span className="timecode muted" aria-label="Duración total">
            / {formatTimecode(end, ed.rate)}
          </span>
        </span>
        <span className="spacer" />
        <button className="btn-icon" disabled={end === 0 || !!rendering} aria-busy={!!rendering}
          onClick={(e) => {
            const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
            setRenderMenu({ x: r.left, y: r.top - 4 })
          }}
          title="Renderizar un tramo a baja resolución para verlo y oírlo exactamente como se exportará (mosaico de caras, efectos de voz y filtros de audio incluidos)">
          <Clapperboard size={15} aria-hidden />
          {rendering ? `Renderizando… ${Math.round((renderJob?.progress ?? 0) * 100)} %` : 'Renderizar'}
        </button>
        {renderMenu && (
          <ContextMenu x={renderMenu.x} y={renderMenu.y} onClose={() => setRenderMenu(null)} items={((): MenuEntry[] => {
            const span = selectionSpan(ed.tracks, ed.selection)
            const t = snapFrame(snapshot.time, ed.rate)
            return [
              { label: 'Lo seleccionado', disabled: !span, onSelect: () => span && void renderRange(span.start, span.end) },
              { label: '10 s desde el cabezal', disabled: t >= end, onSelect: () => void renderRange(t, Math.min(end, t + 10 * FLICKS_PER_SECOND)) },
              { label: 'Todo el montaje', onSelect: () => void renderRange(0, end) },
            ]
          })()} />
        )}
        <button className="btn-icon" disabled={end === 0 || saving} aria-busy={saving} onClick={() => void saveFrame()}
          title="Guardar este fotograma como PNG, igual que en la exportación (color, efectos y subtítulos incluidos)">
          <Camera size={15} aria-hidden />
          {saving ? 'Guardando…' : 'Fotograma'}
        </button>
        <span className="muted small">
          {width}×{height} · {(ed.rate.num / ed.rate.den).toFixed(ed.rate.den === 1 ? 0 : 2)} fps
        </span>
      </div>
      {saved && (
        <div className="banner small" role="status">
          Fotograma guardado: <code>{saved}</code>{' '}
          {bridge().revealPath && (
            <button className="link" onClick={() => void bridge().revealPath!(saved)}>
              Mostrar en la carpeta
            </button>
          )}{' '}
          <button className="link" onClick={() => setSaved(null)}>
            Cerrar
          </button>
        </div>
      )}
    </div>
  )
}
