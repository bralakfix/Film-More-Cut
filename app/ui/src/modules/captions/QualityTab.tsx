import { useState } from 'react'
import { bridge, post } from '../../api/client'
import { useProject } from '../../state/project'
import { useEditor } from '../editor/EditorContext'
import { ISSUE_LABEL } from './helpers'
import { ProofreadBox } from './ProofreadBox'

interface Exported {
  path: string
  format: string
  cues: number
}

/** Informe de calidad (temporización, legibilidad, área segura), correcciones automáticas opcionales y exportación. */
export function QualityTab() {
  const ed = useEditor()
  const { edit, setError } = useProject()
  const [exported, setExported] = useState<Exported[]>([])
  const report = ed.captions?.report
  if (!report) return <p className="muted small">Cargando informe…</p>
  const fixable = report.issues.filter((i) => i.fixable).length

  const exportFile = async (format: 'srt' | 'vtt' | 'ass') => {
    setError(null)
    try {
      const out = await post<Exported>('/api/project/captions/export', { format })
      setExported((prev) => [out, ...prev].slice(0, 6))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <div className="quality">
      <ProofreadBox />
      <div className="row">
        <span className="chip bad">{report.counts.error} errores</span>
        <span className="chip warn">{report.counts.warning} avisos</span>
        <span className="chip info">{report.counts.info} notas</span>
      </div>
      <p className="muted small">
        El informe revisa los {report.cues} subtítulos del montaje: entrada y salida respecto a lo que se dice, duración, longitud,
        solapes, palabras cortadas y legibilidad dentro del área segura. Solo informa: nada cambia sin que lo pidas.
      </p>
      <button
        onClick={() => void edit({ op: 'captions.autofix' })}
        disabled={fixable === 0}
        title="Reparte los textos largos, recorta solapes y alarga los subtítulos demasiado cortos. Se puede deshacer."
      >
        Aplicar correcciones automáticas ({fixable})
      </button>
      <ul className="issues">
        {report.issues.map((i) => (
          <li key={i.id} className={i.severity}>
            <button
              className="link"
              disabled={!i.cue_id}
              onClick={() => i.cue_id && ed.actions.selectCue(i.cue_id)}
              title={i.cue_id ? 'Ir a este subtítulo' : 'Problema de estilo'}
            >
              {ISSUE_LABEL[i.code] ?? i.code}
            </button>
            <span className="small"> — {i.message}</span>
          </li>
        ))}
        {report.issues.length === 0 && <li className="muted small">Sin problemas detectados.</li>}
      </ul>

      <h3>Exportar archivos de subtítulos</h3>
      <div className="row">
        {(['srt', 'vtt', 'ass'] as const).map((f) => (
          <button key={f} onClick={() => void exportFile(f)} disabled={report.cues === 0}>
            {f.toUpperCase()}
          </button>
        ))}
      </div>
      <p className="muted small">
        SRT y VTT llevan solo texto y tiempos; ASS conserva el estilo. Para grabarlos en el video o añadirlos como pista, usa
        «Exportar…».
      </p>
      {exported.map((x) => (
        <p key={x.path} className="small">
          <code>{x.path}</code>{' '}
          {bridge().revealPath && (
            <button className="link" onClick={() => void bridge().revealPath!(x.path)}>
              Mostrar
            </button>
          )}
        </p>
      ))}
    </div>
  )
}
