// Notas e ideas sobre el medio original (etapa 4 del plan A–H): recuadro grande y redimensionable (recuerda su altura),
// borrador guardado solo en este equipo por proyecto y medio (texto y tipo; sobrevive a cambiar de pestaña o de medio, a
// recargar y a cerrar; se borra solo al añadir la nota), lista de este medio o de todo el proyecto, editar, borrar,
// mover al instante actual del original y marcas en la forma de onda. Las notas siguen siendo comentarios del proyecto.
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { MapPin, Pencil, X } from 'lucide-react'
import { del, patch, post } from '../../api/client'
import type { CommentItem, CommentType, MediaItem } from '../../api/types'
import { fileName } from '../../shared/media'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'
import { useProject } from '../../state/project'
import { useEditor } from '../editor/EditorContext'
import { clock, toUiError, type WaveMark } from './highlights'
import {
  NOTE_TYPES, browserStore, clearDraft, draftKey, noteMarks, noteStatus, readDraft, readHeight, sourceTimeAt,
  visibleNotes, writeDraft, writeHeight, type Draft, type NoteScope,
} from './notes'

const SAVE_DELAY_MS = 1000
const STORE_ERROR = 'No se pudo guardar el borrador en este equipo: no cierres sin añadir la nota (el texto sigue aquí).'

export function NotesBox({ item, time, seek, onNoteMarks }: {
  item: MediaItem
  time: number
  seek: (s: number) => void
  onNoteMarks: (marks: WaveMark[]) => void
}) {
  const { project, media } = useProject()
  const ed = useEditor()
  const store = useMemo(browserStore, [])
  const key = draftKey(project?.document.id ?? 'sin-proyecto', item.id)
  const [text, setText] = useState('')
  const [type, setType] = useState<CommentType>('general')
  const [storeError, setStoreError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [adding, setAdding] = useState(false)
  const [addError, setAddError] = useState<string | null>(null)
  const [scope, setScope] = useState<NoteScope>('media')
  const pending = useRef<{ key: string; draft: Draft } | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const area = useRef<HTMLTextAreaElement>(null)
  const timeRef = useRef(time)
  timeRef.current = time
  const getTime = useCallback(() => timeRef.current, [])

  // ---- Borrador ---------------------------------------------------------------------------------------------------
  /** Escribe ya lo pendiente (al cambiar de medio, ocultar la ventana o cerrar). Si falla, se avisa y el texto se queda. */
  const flush = useCallback(() => {
    window.clearTimeout(timer.current)
    const p = pending.current
    if (!p) return
    pending.current = null
    if (writeDraft(store, p.key, p.draft)) {
      setSaved(true)
      setStoreError(null)
    } else {
      setStoreError(STORE_ERROR)
    }
  }, [store])

  useEffect(() => {
    const r = readDraft(store, key)
    setText(r.draft?.text ?? '')
    setType(r.draft?.type ?? 'general')
    setSaved(!!r.draft)
    setStoreError(r.ok ? null : STORE_ERROR)
    setAddError(null)
    return flush // el borrador del medio anterior se guarda antes de cargar el nuevo
  }, [key, store, flush])

  useEffect(() => {
    const onHide = () => document.visibilityState === 'hidden' && flush()
    window.addEventListener('beforeunload', flush)
    document.addEventListener('visibilitychange', onHide)
    return () => {
      window.removeEventListener('beforeunload', flush)
      document.removeEventListener('visibilitychange', onHide)
    }
  }, [flush])

  const schedule = (draft: Draft) => {
    pending.current = { key, draft }
    setSaved(false)
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(flush, SAVE_DELAY_MS)
  }

  // Altura del recuadro: se recuerda (en este equipo) cuando el usuario lo redimensiona.
  useEffect(() => {
    const el = area.current
    if (!el || typeof ResizeObserver === 'undefined') return
    el.style.height = `${readHeight(store)}px`
    let t: number | undefined
    const ro = new ResizeObserver(() => {
      window.clearTimeout(t)
      t = window.setTimeout(() => writeHeight(store, el.getBoundingClientRect().height), 300)
    })
    ro.observe(el)
    return () => {
      window.clearTimeout(t)
      ro.disconnect()
    }
  }, [store])

  const add = async () => {
    if (!text.trim() || adding) return
    setAdding(true)
    setAddError(null)
    try {
      await post('/api/project/comments/on-media', {
        text, type, media_id: item.id, source_time: sourceTimeAt(time, item.duration ?? 0),
      })
      // Solo ahora, con la nota añadida, se borra el borrador.
      window.clearTimeout(timer.current)
      pending.current = null
      if (!clearDraft(store, key)) setStoreError(STORE_ERROR)
      setText('')
      setType('general')
      setSaved(false)
    } catch (e) {
      setAddError(toUiError(e).message) // el texto y el borrador se quedan
    } finally {
      setAdding(false)
    }
  }

  // ---- Lista y marcas ---------------------------------------------------------------------------------------------
  const notes = useMemo(() => visibleNotes(ed.comments, item.id, scope), [ed.comments, item.id, scope])
  const names = useMemo(() => new Map(media.map((m) => [m.id, fileName(m.path)])), [media])
  const marks = useMemo(() => noteMarks(ed.comments, item.id), [ed.comments, item.id])
  useEffect(() => onNoteMarks(marks), [marks, onNoteMarks])
  useEffect(() => () => onNoteMarks([]), [onNoteMarks])

  return (
    <div className="notes-box" data-testid="notes-box">
      <p className="muted small">
        Anota una idea en el instante que estás viendo. Queda anclada a ese punto del original: cuando esa parte esté en la línea de tiempo aparecerá allí y la IA podrá convertirla en un cambio (pestaña Comentarios). Lo que escribes se guarda solo como borrador en este equipo hasta que añades la nota.
      </p>
      <textarea
        ref={area}
        className="notes-area"
        value={text}
        placeholder="p. ej. Aquí hay un buen remate para el corto"
        aria-label="Nota sobre este instante"
        onChange={(e) => {
          setText(e.target.value)
          setAddError(null)
          schedule({ text: e.target.value, type })
        }}
        onBlur={flush}
        // Al soltar el ratón tras redimensionar (el tirador de la esquina) se guarda la altura; el ResizeObserver de
        // arriba lo cubre también, pero no se dispara si la ventana no se está pintando.
        onPointerUp={(e) => writeHeight(store, e.currentTarget.getBoundingClientRect().height)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && text.trim()) {
            e.preventDefault()
            void add()
          }
          e.stopPropagation()
        }}
      />
      <div className="row wrap small">
        <select value={type} aria-label="Tipo de nota" onChange={(e) => {
          const t = e.target.value as CommentType
          setType(t)
          schedule({ text, type: t })
        }}>
          {Object.entries(NOTE_TYPES).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        <button className="primary" disabled={!text.trim() || adding} onClick={() => void add()} title="Añadir la nota en el instante actual (Ctrl+Enter)">
          {adding ? 'Añadiendo…' : `Añadir nota en ${clock(time)}`}
        </button>
        <span className="muted" aria-live="polite">{storeError ? '' : saved && text ? 'Borrador guardado' : ''}</span>
      </div>
      {storeError && <div className="bad-text small">{storeError}</div>}
      {addError && <div className="bad-text small">{addError}</div>}

      <div className="row wrap small">
        <label className="check">
          <input type="radio" name={`notes-scope-${item.id}`} checked={scope === 'media'} onChange={() => setScope('media')} aria-label="Notas de este medio" /> Este medio
        </label>
        <label className="check">
          <input type="radio" name={`notes-scope-${item.id}`} checked={scope === 'project'} onChange={() => setScope('project')} aria-label="Notas de todo el proyecto" /> Todo el proyecto
        </label>
        <span className="muted">{notes.length} {notes.length === 1 ? 'nota' : 'notas'}</span>
      </div>
      <NotesList notes={notes} mediaId={item.id} duration={item.duration ?? 0} names={names} seek={seek} getTime={getTime} />
    </div>
  )
}

/** La lista NO depende del tiempo de reproducción (memorizada): no se redibuja en cada fotograma. */
const NotesList = memo(function NotesList(props: {
  notes: CommentItem[]
  mediaId: string
  duration: number
  names: Map<string, string>
  seek: (s: number) => void
  getTime: () => number
}) {
  if (!props.notes.length) return <p className="muted small">Aún no hay notas aquí.</p>
  return (
    <ul className="note-list">
      {props.notes.map((c) => (
        <NoteRow key={c.id} c={c} own={c.anchor!.media_id === props.mediaId} name={props.names.get(c.anchor!.media_id) ?? ''}
          duration={props.duration} seek={props.seek} getTime={props.getTime} />
      ))}
    </ul>
  )
})

function NoteRow({ c, own, name, duration, seek, getTime }: {
  c: CommentItem
  own: boolean
  name: string
  duration: number
  seek: (s: number) => void
  getTime: () => number
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(c.text)
  const [draftType, setDraftType] = useState<CommentType>(c.type)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const at = c.anchor!.source_time / F

  const run = async (fn: () => Promise<unknown>) => {
    if (busy) return false
    setBusy(true)
    setError(null)
    try {
      await fn()
      return true
    } catch (e) {
      setError(toUiError(e).message)
      return false
    } finally {
      setBusy(false)
    }
  }
  const save = async () => {
    const body: Record<string, unknown> = {}
    if (draft.trim() !== c.text) body.text = draft
    if (draftType !== c.type) body.type = draftType
    if (!Object.keys(body).length) return setEditing(false)
    if (await run(() => patch(`/api/project/comments/${c.id}`, body))) setEditing(false)
  }

  return (
    <li className="small note-row" data-testid="note-row">
      <div className="row wrap">
        <button className="link" disabled={!own} onClick={() => seek(at)} title={own ? 'Ir a este instante' : 'Es de otro medio: ábrelo para ir a él'}>
          {clock(at)}
        </button>
        {!own && <span className="chip">{name}</span>}
        <span className="chip info">{NOTE_TYPES[c.type]}</span>
        {!editing && <span className="note-text">{c.text}</span>}
        <span className="spacer" />
        {own && (
          <button className="icon" disabled={busy} title="Mover la nota al instante actual del original (se puede deshacer)" aria-label={`Mover la nota «${c.text.slice(0, 30)}» al instante actual`}
            onClick={() => void run(() => patch(`/api/project/comments/${c.id}`, { source_time: sourceTimeAt(getTime(), duration) }))}>
            <MapPin size={14} aria-hidden />
          </button>
        )}
        <button className="icon" disabled={busy} aria-label={`Editar la nota «${c.text.slice(0, 30)}»`} title="Editar"
          onClick={() => {
            setDraft(c.text)
            setDraftType(c.type)
            setEditing((v) => !v)
          }}>
          <Pencil size={14} aria-hidden />
        </button>
        <button className="icon" disabled={busy} aria-label={`Borrar la nota «${c.text.slice(0, 30)}»`} title="Borrar (se puede deshacer)"
          onClick={() => {
            if (window.confirm(`¿Borrar la nota «${c.text.slice(0, 60)}»? Se puede deshacer con Ctrl+Z.`)) void run(() => del(`/api/project/comments/${c.id}`))
          }}>
          <X size={14} aria-hidden />
        </button>
      </div>
      {editing && (
        <div className="note-edit">
          <textarea value={draft} rows={3} aria-label="Texto de la nota" onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                e.preventDefault()
                void save()
              }
              if (e.key === 'Escape') setEditing(false)
              e.stopPropagation()
            }} />
          <div className="row wrap">
            <select value={draftType} aria-label="Tipo de la nota" onChange={(e) => setDraftType(e.target.value as CommentType)}>
              {Object.entries(NOTE_TYPES).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <button className="primary" disabled={busy || !draft.trim()} onClick={() => void save()}>Guardar</button>
            <button className="link" onClick={() => setEditing(false)}>Cancelar</button>
          </div>
        </div>
      )}
      <div className="muted">{noteStatus(c)}</div>
      {error && <div className="bad-text">{error}</div>}
    </li>
  )
}
