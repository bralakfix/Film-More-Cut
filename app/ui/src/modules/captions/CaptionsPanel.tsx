import { useCallback, useMemo, useState } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import { useProject } from '../../state/project'
import { useEditor } from '../editor/EditorContext'
import { CueRow } from './CueRow'
import { QualityTab } from './QualityTab'
import { SpeakersBox } from './SpeakersBox'
import { StyleEditor } from './StyleEditor'
import { TextEditTab } from './TextEditTab'
import { TranscribeBox } from './TranscribeBox'
import { TranslateBox } from './TranslateBox'
import { VoiceSamples, sampleKey, type VoiceSample } from './VoiceSamples'
import { formatSeconds, issuesByCue, languageLabel, parseSeconds } from './helpers'

type Tab = 'text' | 'cut' | 'style' | 'quality'
const NO_SPEAKERS: string[] = []

/** Panel de subtítulos: generar, revisar y editar el texto, estilo y calidad. */
export function CaptionsPanel() {
  const ed = useEditor()
  const { edit, setError } = useProject()
  const [tab, setTab] = useState<Tab>('text')
  const [shift, setShift] = useState('0')
  const data = ed.captions
  const issues = issuesByCue(data?.report.issues ?? [])
  const cues = data?.cues ?? []
  const hasSets = (data?.sets.length ?? 0) > 0
  const errors = data?.report.counts.error ?? 0
  // Nombres de hablante de cada conjunto (estable entre renders para no repintar todas las filas).
  // Subtítulos elegidos como muestra de la voz de una persona («Guardar voz» con ellos).
  const [samples, setSamples] = useState<Map<string, VoiceSample>>(new Map())
  const toggleSample = useCallback((s: VoiceSample) => {
    setSamples((prev) => {
      const next = new Map(prev)
      const key = sampleKey(s.set_id, s.segment_id)
      if (next.has(key)) next.delete(key)
      else next.set(key, s)
      return next
    })
  }, [])
  const allSpeakers = useMemo(() => [...new Set((data?.sets ?? []).flatMap((s) => s.speakers.map((x) => x.name)))], [data?.sets])
  const speakersBySet = useMemo(() => new Map((data?.sets ?? []).map((s) => [s.id, s.speakers.map((x) => x.name)])), [data?.sets])

  return (
    <section className="side-panel captions-panel">
      <div className="panel-head">
        <h2>Subtítulos</h2>
        <button className={`btn-icon ${ed.showSubtitles ? 'on' : ''}`} onClick={() => ed.setShowSubtitles(!ed.showSubtitles)} aria-pressed={ed.showSubtitles}
          title="Mostrar u ocultar los subtítulos en la vista previa">
          {ed.showSubtitles ? <Eye size={15} aria-hidden /> : <EyeOff size={15} aria-hidden />}
          Vista previa
        </button>
      </div>
      <div className="tabs small-tabs inner" role="tablist">
        <button role="tab" aria-selected={tab === 'text'} onClick={() => setTab('text')}>
          Texto
        </button>
        <button role="tab" aria-selected={tab === 'cut'} onClick={() => setTab('cut')} title="Cortar el vídeo borrando palabras de la transcripción">
          Cortar por texto
        </button>
        <button role="tab" aria-selected={tab === 'style'} onClick={() => setTab('style')}>
          Estilo
        </button>
        <button role="tab" aria-selected={tab === 'quality'} onClick={() => setTab('quality')}>
          Calidad{errors > 0 && <span className="count bad">{errors}</span>}
        </button>
      </div>

      {tab === 'text' && (
        <>
          <TranscribeBox />
          {hasSets && <SpeakersBox />}
          {hasSets && <TranslateBox />}
          {hasSets && data && (
            <>
              <div className="sets small muted">
                {data.sets.map((s) => (
                  <div key={s.id}>
                    {s.words} palabras · {s.segments} subtítulos · {languageLabel(s.language)}
                    {s.uncertain > 0 && ` · ${s.uncertain} dudosas`}
                    {s.dropped > 0 && ` · ${s.dropped} frase(s) descartada(s) por parecer inventadas`}
                  </div>
                ))}
              </div>
              <div className="row small" title="Desplaza toda la sincronización si las marcas de tiempo van adelantadas o atrasadas">
                <label>
                  Desfase global
                  <input value={shift} onChange={(e) => setShift(e.target.value)} aria-label="Desfase global en segundos" style={{ width: 56 }} />
                </label>
                <span className="muted">s</span>
                <button
                  onClick={() => {
                    const delta = parseSeconds(shift.replace('-', ''))
                    if (delta === null || delta === 0) {
                      setError('Escribe un desfase en segundos, p. ej. 0,2 o -0,3.')
                      return
                    }
                    void edit({ op: 'caption.shift', set_id: data.sets[0].id, delta: shift.trim().startsWith('-') ? -delta : delta })
                  }}
                >
                  Aplicar
                </button>
              </div>
            </>
          )}
          {hasSets && cues.length === 0 && (
            <p className="muted small">
              Los subtítulos existen, pero ningún clip del montaje usa ese medio: añádelo a la línea de tiempo para verlos y editarlos.
            </p>
          )}
          <VoiceSamples samples={[...samples.values()]} speakers={allSpeakers} onClear={() => setSamples(new Map())} onError={setError} />
          <ol className="cue-list">
            {cues.map((cue, i) => (
              <CueRow
                key={cue.id}
                cue={cue}
                issues={issues.get(cue.id) ?? []}
                selected={ed.selectedCueId === cue.id}
                rate={ed.rate}
                canMerge={cues[i + 1]?.set_id === cue.set_id && cues[i + 1]?.clip_id === cue.clip_id}
                speakers={speakersBySet.get(cue.set_id) ?? NO_SPEAKERS}
                sampled={samples.has(sampleKey(cue.set_id, cue.segment_id))}
                onToggleSample={toggleSample}
                onSelect={() => ed.actions.selectCue(cue.id)}
                edit={edit}
                onError={setError}
              />
            ))}
          </ol>
          {cues.length > 0 && (
            <p className="muted small">
              Clic en una palabra: la resalta (se ve con el color de resalte). Las palabras con subrayado naranja son dudosas: revísalas y
              confírmalas con ✓. Entrada de {formatSeconds(cues[0].start)} s a {formatSeconds(cues[cues.length - 1].end)} s.
            </p>
          )}
        </>
      )}
      {tab === 'cut' && <TextEditTab />}
      {tab === 'style' && <StyleEditor />}
      {tab === 'quality' && <QualityTab />}
    </section>
  )
}
