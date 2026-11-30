import { useEffect, useState } from 'react'
import { post, previewRenderUrl } from '../../api/client'
import { formatTimecode } from '../../shared/timebase'
import { useProject } from '../../state/project'
import { useEditor, type PreviewRender } from '../editor/EditorContext'

/** El tramo renderizado (540p como máximo, con el plan de la exportación): se ve y se oye todo, también lo que el visor
 * del montaje no muestra (mosaico de caras, efectos de voz, filtros de audio…). */
export function RenderedPreview({ render, onBack }: { render: PreviewRender; onBack: () => void }) {
  const ed = useEditor()
  const { project } = useProject()
  const version = project?.version
  // ¿Sigue al día? Se pregunta al servicio qué archivo le toca al montaje actual (sin renderizar nada): si al deshacer se
  // vuelve a lo renderizado, deja de estar desfasado.
  const [stale, setStale] = useState(false)
  useEffect(() => {
    if (version === render.version) return setStale(false)
    let live = true
    post<{ key: string }>('/api/project/preview-render', { start: render.range[0], end: render.range[1], check_only: true })
      .then((r) => live && setStale(r.key !== render.key))
      .catch(() => live && setStale(true))
    return () => {
      live = false
    }
  }, [version, render])
  return (
    <div className="center-body rendered-preview">
      <video key={render.key} src={previewRenderUrl(render.key)} controls autoPlay className="rendered-video" aria-label="Vista previa renderizada" />
      <div className="row small">
        <span className="muted">
          Tramo {formatTimecode(render.range[0], ed.rate)} – {formatTimecode(render.range[1], ed.rate)} · como se exportará, a menor resolución
        </span>
        <span className="spacer" />
        <button className="link" onClick={onBack}>Volver al montaje</button>
      </div>
      {stale && <p className="warn-text small">El montaje cambió después de renderizar: vuelve a renderizar para ver los cambios.</p>}
    </div>
  )
}
