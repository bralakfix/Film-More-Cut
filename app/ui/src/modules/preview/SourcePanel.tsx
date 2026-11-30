import { useCallback, useEffect, useMemo, useState } from 'react'
import { X } from 'lucide-react'
import { del, post } from '../../api/client'
import type { MediaItem, MediaSection } from '../../api/types'
import { useScreenActive } from '../../shared/screen'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'
import { useProject } from '../../state/project'
import { HighlightsPanel } from './HighlightsPanel'
import { NotesBox } from './NotesBox'
import { clock, type WaveMark } from './highlights'
const SPLITS = [1, 2, 5, 10, 15, 30]

/** Panel del medio original: es el respaldo (nunca cambia) del que se sacan secciones, momentos destacados y notas. */
export function SourcePanel(props: {
  item: MediaItem
  time: number
  seek: (s: number) => void
  /** Reproducir de A a B (previsualizar un momento destacado) y marcas para la forma de onda. */
  playRange: (from: number, to: number) => void
  onMarks: (marks: WaveMark[]) => void
  /** Marcas de las notas para la forma de onda (etapa 4). */
  onNoteMarks: (marks: WaveMark[]) => void
}) {
  const { item, time, seek } = props
  const { edit, setError } = useProject()
  const [markIn, setMarkIn] = useState<number | null>(null)
  const [markOut, setMarkOut] = useState<number | null>(null)
  const [name, setName] = useState('')
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [every, setEvery] = useState(5)
  const sections = useMemo(() => [...(item.sections ?? [])].sort((a, b) => a.start - b.start), [item.sections])
  // Propiedades ESTABLES para el panel de destacados (memorizado): el tiempo cambia en cada fotograma y, sin esto, se
  // redibujaban todas sus filas mientras se reproduce (con 71 momentos, 55 ms por fotograma).
  const pickedSections = useMemo(() => sections.filter((s) => picked.has(s.id)), [sections, picked])
  const setBoth = useCallback((a: number | null, b: number | null) => {
    setMarkIn(a)
    setMarkOut(b)
  }, [])
  const hasAudio = item.kind === 'audio' || !!item.probe.audio

  // Atajos: I = entrada, O = salida (como en cualquier editor), solo con el editor a la vista.
  const screenActive = useScreenActive()
  useEffect(() => {
    if (!screenActive) return
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement || e.target instanceof HTMLSelectElement) return
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (e.key === 'i') setMarkIn(time)
      else if (e.key === 'o') setMarkOut(time)
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [time, screenActive])

  const guard = async (fn: () => Promise<unknown>) => {
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }
  const duration = item.duration ? item.duration / F : 0
  const valid = markIn !== null && markOut !== null && markOut - markIn >= 0.1 && markOut <= duration + 0.01
  const save = () =>
    guard(async () => {
      await edit({ op: 'media.section.add', media_id: item.id, start: Math.round(markIn! * F), end: Math.min(item.duration ?? 0, Math.round(markOut! * F)), name: name.trim() || undefined })
      setName('')
      setMarkIn(null)
      setMarkOut(null)
    })
  const toTimeline = (ids: string[]) => guard(async () => void (await post(`/api/media/${item.id}/sections/to-timeline`, { section_ids: ids, gap_s: 0 })))
  const chosen = sections.filter((s) => picked.has(s.id)).map((s) => s.id)

  return (
    <div className="source-panel" data-testid="source-panel">
      <p className="muted small">
        Este es el medio <strong>original</strong>: nunca se modifica. Marca tramos (I = entrada, O = salida), guárdalos como secciones y añádelos a la línea de tiempo cuando quieras; lo que no uses sigue aquí.
      </p>

      <h3>Secciones</h3>
      <div className="row wrap small">
        <button onClick={() => setMarkIn(time)} title="Entrada (I)">
          Entrada: {markIn === null ? '—' : clock(markIn)}
        </button>
        <button onClick={() => setMarkOut(time)} title="Salida (O)">
          Salida: {markOut === null ? '—' : clock(markOut)}
        </button>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Nombre (opcional)" maxLength={80} aria-label="Nombre de la sección" onKeyDown={(e) => e.stopPropagation()} />
        <button className="primary" disabled={!valid} onClick={() => void save()}>
          Guardar sección
        </button>
      </div>
      {sections.length === 0 && <p className="muted small">Aún no hay secciones. Marca una entrada y una salida, o divide el medio en partes iguales.</p>}
      <ul className="section-list">
        {sections.map((s) => (
          <SectionRow
            key={s.id}
            s={s}
            picked={picked.has(s.id)}
            onPick={(on) => setPicked((p) => (on ? new Set(p).add(s.id) : new Set([...p].filter((x) => x !== s.id))))}
            onGo={() => seek(s.start / F)}
            onUse={() => {
              setMarkIn(s.start / F)
              setMarkOut(s.end / F)
              seek(s.start / F)
            }}
            onRename={(n) => guard(() => edit({ op: 'media.section.update', media_id: item.id, section_id: s.id, name: n }))}
            onDelete={() => guard(() => del(`/api/media/${item.id}/sections/${s.id}`))}
            onAdd={() => toTimeline([s.id])}
          />
        ))}
      </ul>
      {sections.length > 0 && (
        <div className="row wrap small">
          <button disabled={chosen.length === 0} onClick={() => void toTimeline(chosen)}>
            Añadir las marcadas a la línea de tiempo ({chosen.length})
          </button>
          <button onClick={() => void toTimeline(sections.map((s) => s.id))}>Añadir todas</button>
        </div>
      )}
      <div className="row wrap small">
        <label>
          Dividir el medio en partes de
          <select value={every} onChange={(e) => setEvery(Number(e.target.value))} aria-label="Duración de cada parte">
            {SPLITS.map((m) => (
              <option key={m} value={m}>
                {m} min
              </option>
            ))}
          </select>
        </label>
        <button onClick={() => void guard(async () => void (await post(`/api/media/${item.id}/sections/split`, { every_s: every * 60 })))}>Dividir</button>
      </div>

      {hasAudio && (
        <>
          <h3>Momentos destacados</h3>
          <HighlightsPanel
            item={item}
            seek={seek}
            playRange={props.playRange}
            onMarks={props.onMarks}
            markIn={markIn}
            markOut={markOut}
            setMarks={setBoth}
            pickedSections={pickedSections}
          />
        </>
      )}

      <h3>Notas e ideas</h3>
      <NotesBox item={item} time={time} seek={seek} onNoteMarks={props.onNoteMarks} />
    </div>
  )
}

function SectionRow(props: {
  s: MediaSection
  picked: boolean
  onPick: (on: boolean) => void
  onGo: () => void
  onUse: () => void
  onRename: (name: string) => Promise<void>
  onDelete: () => Promise<void>
  onAdd: () => Promise<void>
}) {
  const { s } = props
  const [draft, setDraft] = useState(s.name)
  useEffect(() => setDraft(s.name), [s.name])
  const length = (s.end - s.start) / F
  return (
    <li className="small section-row">
      <label className="check">
        <input type="checkbox" checked={props.picked} onChange={(e) => props.onPick(e.target.checked)} aria-label={`Marcar ${s.name}`} />
      </label>
      <input
        value={draft}
        maxLength={80}
        aria-label={`Nombre de ${s.name}`}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => draft.trim() && draft.trim() !== s.name && void props.onRename(draft.trim())}
        onKeyDown={(e) => {
          if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
          e.stopPropagation()
        }}
      />
      <button className="link" onClick={props.onGo} title="Ir al inicio de la sección">
        {clock(s.start / F)}–{clock(s.end / F)}
      </button>
      <span className="muted">{clock(length)}</span>
      {s.origin === 'highlight' && <span className="chip info" title={(s.reasons ?? []).join(' · ')}>destacado</span>}
      <button onClick={props.onUse} title="Cargar su entrada y salida para ajustarlas">
        Ajustar
      </button>
      <button onClick={() => void props.onAdd()}>Añadir</button>
      <button className="icon" aria-label={`Quitar ${s.name}`} onClick={() => void props.onDelete()}>
        <X size={14} aria-hidden />
      </button>
    </li>
  )
}
