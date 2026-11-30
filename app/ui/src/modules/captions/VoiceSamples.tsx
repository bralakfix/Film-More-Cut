import { useState } from 'react'
import { post } from '../../api/client'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'

/** Un subtítulo elegido como muestra de la voz de una persona. */
export interface VoiceSample {
  set_id: string
  segment_id: string
  /** Duración del subtítulo (flicks). */
  duration: number
  speaker: string | null
}

export const sampleKey = (setId: string, segmentId: string) => `${setId}:${segmentId}`
/** Mínimo de voz que pide el servicio (`voices.MIN_SAMPLE_S`). */
export const MIN_SAMPLE_S = 2

/** Segundos de voz de las muestras (aproximado: el servicio usa como mucho 8 s de cada una y 60 s en total). */
export function sampleSeconds(samples: VoiceSample[]): number {
  return samples.reduce((s, x) => s + Math.min(8, x.duration / F), 0)
}

/** Nombre propuesto: el hablante que más se repite en las muestras (o ninguno). */
export function defaultVoiceName(samples: VoiceSample[]): string {
  const count = new Map<string, number>()
  for (const s of samples) if (s.speaker) count.set(s.speaker, (count.get(s.speaker) ?? 0) + 1)
  return [...count.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? ''
}

/** Por qué no se puede guardar todavía, o null. */
export function saveSamplesBlocker(samples: VoiceSample[], name: string): string | null {
  if (!samples.length) return 'Elige subtítulos de esa persona con «Muestra de voz».'
  if (!name.trim()) return 'Escribe o elige de quién es la voz.'
  if (sampleSeconds(samples) < MIN_SAMPLE_S) return `Hace falta al menos ${MIN_SAMPLE_S} s de voz: elige más subtítulos.`
  return null
}

const OTHER = '\u0000otro'

/** Guarda la voz de una persona con los subtítulos que el usuario eligió como suyos (para reconocerla al separar hablantes). */
export function VoiceSamples({ samples, speakers, onClear, onError }: {
  samples: VoiceSample[]
  speakers: string[]
  onClear: () => void
  onError: (message: string | null) => void
}) {
  const suggested = defaultVoiceName(samples)
  const [picked, setPicked] = useState<string | null>(null)
  const [typing, setTyping] = useState(false)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const name = picked ?? suggested
  const seconds = sampleSeconds(samples)
  const blocker = saveSamplesBlocker(samples, name)
  const options = name && !speakers.includes(name) ? [...speakers, name] : speakers

  const save = async () => {
    if (blocker || busy) return
    setBusy(true)
    onError(null)
    try {
      const r = await post<{ voice: { name: string; samples: number }; seconds: number }>('/api/voices/from-captions', {
        name: name.trim(),
        segments: samples.map((s) => ({ set_id: s.set_id, segment_id: s.segment_id })),
      })
      setNote(
        `Voz de ${r.voice.name} guardada con ${r.seconds.toFixed(1).replace('.', ',')} s` +
          (r.voice.samples > 1 ? ` (afinada: ${r.voice.samples} veces guardada).` : '.') +
          ' Se reconocerá al separar hablantes.',
      )
      setPicked(null)
      onClear()
      window.dispatchEvent(new Event('vedit:voices-changed'))
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  if (!samples.length) return note ? <p className="small ok-text" data-testid="voice-samples-note">{note}</p> : null
  return (
    <div className="card voice-samples" data-testid="voice-samples">
      <p className="small">
        <strong>Muestra de voz:</strong> {samples.length} subtítulo{samples.length === 1 ? '' : 's'} (unos {seconds.toFixed(1).replace('.', ',')} s).
        Elige solo subtítulos donde habla esa persona sola; cuantos más y más largos, mejor se reconoce.
      </p>
      <div className="row small">
        <label>
          Es la voz de
          {typing ? (
            <input
              autoFocus
              maxLength={40}
              value={picked ?? ''}
              placeholder="Nombre"
              onChange={(e) => setPicked(e.target.value)}
              onBlur={() => setTyping(false)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === 'Escape') setTyping(false)
                e.stopPropagation()
              }}
              aria-label="Nombre de la persona"
            />
          ) : (
            <select
              value={name}
              onChange={(e) => (e.target.value === OTHER ? (setPicked(''), setTyping(true)) : setPicked(e.target.value))}
              aria-label="De quién es la voz"
            >
              {!name && <option value="">Elige…</option>}
              {options.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
              <option value={OTHER}>Otro nombre…</option>
            </select>
          )}
        </label>
        <button className="primary" disabled={!!blocker || busy} title={blocker ?? 'Guarda la voz para reconocerla en este y otros proyectos'} onClick={() => void save()}>
          {busy ? 'Guardando…' : 'Guardar voz'}
        </button>
        <button onClick={onClear}>Vaciar</button>
      </div>
    </div>
  )
}
