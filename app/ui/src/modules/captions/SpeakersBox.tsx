import { useCallback, useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { api, del, post } from '../../api/client'
import { fileName } from '../../shared/media'
import { useProject } from '../../state/project'
import { useEditor } from '../editor/EditorContext'

interface Speaker {
  id: number
  label: string
  speech_s: number
  /** Tiene huella de voz (se puede guardar su voz). */
  has_print?: boolean
  /** Reconocido con una voz guardada al separar. */
  recognized?: { voice_id: string; name: string; score: number }
}
interface SavedVoice {
  id: string
  name: string
  samples: number
  created_at: string
  source?: { media?: string | null }
}

/** Por qué no se puede guardar la voz de un hablante (o null si se puede). */
export function saveVoiceBlocker(s: Pick<Speaker, 'id' | 'label' | 'has_print'>): string | null {
  if (!s.has_print) return 'Este análisis no tiene su huella de voz (versión anterior o habla muy poco): vuelve a separar.'
  if (s.label === `Hablante ${s.id + 1}`) return 'Ponle un nombre antes de guardar su voz.'
  return null
}
interface Analysis {
  id: string
  media_id: string
  audio_s: number
  seconds: number
  speakers: Speaker[]
  turn_count: number
  /** Personas pedidas (null = que lo decidiera el programa). */
  num_speakers_requested?: number | null
}

/** Elección de personas por medio, guardada mientras dura la sesión: el cuadro se desmonta al cambiar de pestaña o de
 * biblioteca, y antes volvía a «Que lo decida el programa» aunque se hubiera elegido un número. */
const COUNT_KEY = (mediaId: string) => `vedit.speakers.count.${mediaId}`
export function rememberedCount(mediaId: string, storage: Pick<Storage, 'getItem'> | null = safeSession()): string {
  try {
    const v = storage?.getItem(COUNT_KEY(mediaId))
    return v && /^(auto|[1-9])$/.test(v) ? v : 'auto'
  } catch {
    return 'auto'
  }
}
function safeSession(): Storage | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

/** Lo que se pidió en un análisis, en palabras. */
export const requestedLabel = (n: number | null | undefined): string =>
  n == null ? 'lo decidió el programa' : `pediste ${n} ${n === 1 ? 'persona' : 'personas'}`

const fmtSeconds = (s: number) => (s >= 60 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.round(s)} s`)

/** Separar hablantes: quién habla en un medio (modelo local) y etiquetar con su nombre los subtítulos. */
export function SpeakersBox() {
  const ed = useEditor()
  const { jobs, setError, project, edit } = useProject()
  const [info, setInfo] = useState<{ installed: boolean; max_speakers: number } | null>(null)
  const [analyses, setAnalyses] = useState<Analysis[]>([])
  const [voices, setVoices] = useState<SavedVoice[]>([])
  const [voiceNote, setVoiceNote] = useState<string | null>(null)
  const [mediaId, setMediaId] = useState('')
  const [chosen, setChosen] = useState('auto')
  const withCaptions = ed.media.filter((m) => ed.captions?.sets.some((s) => s.media_id === m.id))
  const running = jobs.find((j) => j.type === 'diarization.run' && ['queued', 'running', 'cancelling'].includes(j.status))
  const lastDone = jobs.find((j) => j.type === 'diarization.run' && j.status === 'done')
  const version = project?.version

  const reload = useCallback(async () => {
    try {
      setAnalyses((await api<{ analyses: Analysis[] }>('/api/diarization')).analyses)
    } catch {
      setAnalyses([])
    }
    try {
      setVoices((await api<{ voices: SavedVoice[] }>('/api/voices')).voices)
    } catch {
      setVoices([])
    }
  }, [])
  useEffect(() => {
    api<{ installed: boolean; max_speakers: number }>('/api/diarization/info').then(setInfo).catch(() => setInfo(null))
  }, [lastDone?.id])
  useEffect(() => {
    void reload()
  }, [reload, lastDone?.id, version])
  useEffect(() => {
    // Voces guardadas desde «Muestra de voz» (en la lista de subtítulos).
    const onChanged = () => void reload()
    window.addEventListener('vedit:voices-changed', onChanged)
    return () => window.removeEventListener('vedit:voices-changed', onChanged)
  }, [reload])
  useEffect(() => {
    if (!withCaptions.some((m) => m.id === mediaId)) setMediaId(withCaptions[0]?.id ?? '')
  }, [withCaptions, mediaId])

  // Al cambiar de medio se recupera lo elegido para él; mientras separa, se muestra lo que lleva la tarea en marcha.
  useEffect(() => {
    if (mediaId) setChosen(rememberedCount(mediaId))
  }, [mediaId])
  const runningCount = (running?.params as { num_speakers?: number | null } | undefined)?.num_speakers
  const count = running ? (runningCount == null ? 'auto' : String(runningCount)) : chosen
  const setCount = (v: string) => {
    setChosen(v)
    try {
      safeSession()?.setItem(COUNT_KEY(mediaId), v)
    } catch {
      // sin almacenamiento de sesión: se recuerda solo mientras el cuadro esté a la vista
    }
  }

  const guard = async (fn: () => Promise<unknown>) => {
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
    void reload()
  }

  const cset = ed.captions?.sets.find((s) => s.media_id === mediaId)
  const style = ed.captions?.style

  if (withCaptions.length === 0) return null
  return (
    <div className="speakers" data-testid="speakers-box">
      <h3>Hablantes</h3>
      <p className="muted small">Separa las voces del medio con un modelo local y escribe quién habla en cada subtítulo.</p>
      {info && !info.installed ? (
        <div className="banner small">
          Falta el modelo (34 MB, MIT y Apache-2.0).{' '}
          <button className="link" onClick={ed.openModels}>
            Abrir modelos
          </button>
        </div>
      ) : (
        <>
          <label className="select-field">
            Medio
            <select value={mediaId} onChange={(e) => setMediaId(e.target.value)} disabled={!!running}>
              {withCaptions.map((m) => (
                <option key={m.id} value={m.id}>
                  {fileName(m.path)}
                </option>
              ))}
            </select>
          </label>
          <label className="select-field">
            Personas
            <select value={count} onChange={(e) => setCount(e.target.value)} disabled={!!running}>
              <option value="auto">Que lo decida el programa</option>
              {Array.from({ length: Math.min(info?.max_speakers ?? 8, 8) }, (_, i) => i + 1).map((n) => (
                <option key={n} value={n}>
                  {n} {n === 1 ? 'persona' : 'personas'}
                </option>
              ))}
            </select>
          </label>
          {running ? (
            <div className="row small">
              <progress max={1} value={running.progress} />
              <span>{Math.round(running.progress * 100)} %</span>
            </div>
          ) : (
            <button className="primary" disabled={!mediaId} onClick={() => void guard(() => post('/api/diarization', { media_id: mediaId, num_speakers: count === 'auto' ? null : Number(count) }))}>
              Separar hablantes
            </button>
          )}
        </>
      )}
      {cset && cset.speakers.length > 0 && (
        <div className="track-card" data-testid="speaker-colors">
          <strong className="small">Color del texto de cada hablante</strong>
          {cset.speakers.map((s) => (
            <SpeakerColor key={s.name} name={s.name} color={s.color} onCommit={(color) => guard(() => edit({ op: 'captions.speakers', set_id: cset.id, speakers: [{ name: s.name, color }] }))} />
          ))}
          <label className="check small">
            <input
              type="checkbox"
              checked={!!style?.speaker_names}
              onChange={(e) => void guard(() => edit({ op: 'caption.style', style: { speaker_names: e.target.checked } }))}
            />
            Escribir el nombre delante («Ana: …»), también en SRT
          </label>
          <p className="muted small">Se ve en el visor y en el video exportado. En WebVTT el nombre va siempre como etiqueta de voz.</p>
        </div>
      )}
      {analyses.map((a) => (
        <div key={a.id} className="track-card" data-testid="diarization">
          <div className="row wrap small">
            <strong>{a.speakers.length} hablante{a.speakers.length === 1 ? '' : 's'}</strong>
            <span className="muted">
              {a.turn_count} intervenciones · {a.seconds} s · {requestedLabel(a.num_speakers_requested)}
            </span>
            <span className="spacer" />
            <button className="icon" aria-label="Borrar análisis de hablantes" onClick={() => void guard(() => del(`/api/diarization/${a.id}`))}>
              <X size={14} aria-hidden />
            </button>
          </div>
          {a.speakers.map((s) => (
            <SpeakerName
              key={s.id}
              speaker={s}
              onRename={(label) => guard(() => post(`/api/diarization/${a.id}/rename`, { speaker: s.id, label }))}
              onSaveVoice={() =>
                guard(async () => {
                  const v = await post<SavedVoice>(`/api/diarization/${a.id}/voices`, { speaker: s.id })
                  setVoiceNote(v.samples > 1 ? `Voz de ${v.name} afinada (${v.samples} muestras).` : `Voz de ${v.name} guardada: se reconocerá al separar hablantes.`)
                })
              }
            />
          ))}
          <div className="row">
            <button onClick={() => void guard(() => post(`/api/diarization/${a.id}/apply`))}>Etiquetar los subtítulos</button>
            <button onClick={() => void guard(() => post('/api/diarization/clear', { media_id: a.media_id }))}>Quitar etiquetas</button>
          </div>
        </div>
      ))}
      {voiceNote && (
        <p className="small ok-text" role="status">
          {voiceNote}
        </p>
      )}
      <details className="track-card" data-testid="saved-voices">
        <summary className="small">Voces guardadas ({voices.length})</summary>
        <p className="muted small">
          Al separar hablantes, quien suene claramente a una voz guardada recibe su nombre (si hay dudas, se queda sin nombre). Se guardan solo en este
          equipo y valen para todos los proyectos. Luego «Etiquetar los subtítulos» pone esos nombres en cada subtítulo.
        </p>
        {voices.map((v) => (
          <div key={v.id} className="row small">
            <strong>{v.name}</strong>
            <span className="muted">
              {v.samples} muestra{v.samples === 1 ? '' : 's'}
              {v.source?.media ? ` · de ${v.source.media}` : ''}
            </span>
            <span className="spacer" />
            <button className="icon" aria-label={`Borrar la voz de ${v.name}`} onClick={() => void guard(() => del(`/api/voices/${v.id}`))}>
              <X size={14} aria-hidden />
            </button>
          </div>
        ))}
      </details>
    </div>
  )
}

/** Color de un hablante. El selector avisa en cada movimiento: se guarda medio segundo después del último. */
function SpeakerColor({ name, color, onCommit }: { name: string; color: string; onCommit: (color: string) => Promise<void> }) {
  const [draft, setDraft] = useState(color)
  const commit = useRef(onCommit)
  commit.current = onCommit
  useEffect(() => setDraft(color), [color])
  useEffect(() => {
    if (draft.toUpperCase() === color.toUpperCase()) return
    const t = window.setTimeout(() => void commit.current(draft.toUpperCase()), 500)
    return () => window.clearTimeout(t)
  }, [draft, color])
  return (
    <label className="row small speaker-color">
      <input type="color" value={draft} aria-label={`Color de ${name}`} onChange={(e) => setDraft(e.target.value)} />
      <span style={{ color: draft }}>{name}</span>
    </label>
  )
}

function SpeakerName({ speaker, onRename, onSaveVoice }: { speaker: Speaker; onRename: (label: string) => Promise<void>; onSaveVoice: () => Promise<void> }) {
  const [draft, setDraft] = useState(speaker.label)
  const blocker = saveVoiceBlocker(speaker)
  useEffect(() => setDraft(speaker.label), [speaker.label])
  return (
    <div className="row small">
      <input
        value={draft}
        maxLength={40}
        aria-label={`Nombre del hablante ${speaker.id + 1}`}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => draft.trim() && draft.trim() !== speaker.label && void onRename(draft.trim())}
        onKeyDown={(e) => {
          if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
          e.stopPropagation()
        }}
      />
      <span className="muted">habla {fmtSeconds(speaker.speech_s)}</span>
      {speaker.recognized && (
        <span className="chip ok" title={`Reconocido por la voz guardada de ${speaker.recognized.name} (parecido ${Math.round(speaker.recognized.score * 100)} %)`}>
          voz reconocida
        </span>
      )}
      <button className="link" disabled={!!blocker} title={blocker ?? 'Guarda esta voz con su nombre para reconocerla al separar hablantes en cualquier proyecto'} onClick={() => void onSaveVoice()}>
        Guardar voz
      </button>
    </div>
  )
}
