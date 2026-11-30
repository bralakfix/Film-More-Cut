import { memo, useEffect, useRef, useState } from 'react'
import { Check } from 'lucide-react'
import { post } from '../../api/client'
import type { CaptionCue, CaptionIssue } from '../../api/types'
import { formatTimecode, type Rate } from '../../shared/timebase'
import type { VoiceSample } from './VoiceSamples'
import { ISSUE_LABEL, canSplitAt, formatSeconds, parseSeconds, wordIndexAtCaret, worstSeverity } from './helpers'

interface Props {
  cue: CaptionCue
  issues: CaptionIssue[]
  selected: boolean
  rate: Rate
  canMerge: boolean
  /** Hablantes conocidos del conjunto de subtítulos (para corregir quién habla). */
  speakers: string[]
  /** Elegido como muestra de voz. */
  sampled: boolean
  onToggleSample: (s: VoiceSample) => void
  onSelect: () => void
  edit: (op: Record<string, unknown>) => Promise<unknown>
  onError: (message: string) => void
}

/** Un subtítulo del montaje: texto por palabras (clic = resaltar), tiempos, división, unión y reproceso. */
export const CueRow = memo(function CueRow({ cue, issues, selected, rate, canMerge, speakers, sampled, onToggleSample, onSelect, edit, onError }: Props) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(cue.text)
  const area = useRef<HTMLTextAreaElement>(null)
  const row = useRef<HTMLLIElement>(null)
  const [start, setStart] = useState(formatSeconds(cue.start))
  const [end, setEnd] = useState(formatSeconds(cue.end))
  const severity = worstSeverity(issues)

  useEffect(() => {
    if (!editing) setDraft(cue.text)
    setStart(formatSeconds(cue.start))
    setEnd(formatSeconds(cue.end))
  }, [cue, editing])

  useEffect(() => {
    if (selected) row.current?.scrollIntoView({ block: 'nearest' })
  }, [selected])

  const save = async () => {
    const text = draft.trim()
    if (text && text !== cue.text) await edit({ op: 'caption.edit_text', set_id: cue.set_id, segment_id: cue.segment_id, text })
    setEditing(false)
  }

  const commitTime = (which: 'start' | 'end', raw: string) => {
    const t = parseSeconds(raw)
    if (t === null) {
      setStart(formatSeconds(cue.start))
      setEnd(formatSeconds(cue.end))
      return
    }
    if (t !== (which === 'start' ? cue.start : cue.end)) void edit({ op: 'caption.cue_timing', cue_id: cue.id, [which]: t })
  }

  const wordOp = (wordId: string, patch: Record<string, unknown>) =>
    edit({ op: 'caption.word', set_id: cue.set_id, segment_id: cue.segment_id, word_id: wordId, ...patch })

  const split = () => {
    const el = area.current
    if (!el) return
    const index = wordIndexAtCaret(draft, el.selectionStart)
    // Si el texto cambió, primero se guarda y después se divide por el mismo punto.
    void (async () => {
      if (draft.trim() !== cue.text) await save()
      await edit({ op: 'caption.split', set_id: cue.set_id, segment_id: cue.segment_id, index })
      setEditing(false)
    })()
  }

  const reprocess = async () => {
    try {
      await post(`/api/project/captions/${cue.set_id}/reprocess`, { segment_ids: [cue.segment_id] })
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <li ref={row} className={`cue ${selected ? 'selected' : ''} ${severity ?? ''}`} onClick={onSelect}>
      <div className="row cue-head">
        <span className="timecode small">{formatTimecode(cue.start, rate)}</span>
        {[...new Set(cue.words.map((w) => w.speaker).filter((s): s is string => !!s))].map((s) => (
          <span key={s} className="chip info" title="Quién habla en este subtítulo" style={s === cue.speaker && cue.speaker_color ? { color: cue.speaker_color } : undefined}>
            🗣 {s}
          </span>
        ))}
        {sampled && (
          <span className="chip ok" title="Elegido como muestra de voz (arriba: «Guardar voz»)">
            🎙 muestra
          </span>
        )}
        {issues.slice(0, 3).map((i) => (
          <span key={i.id} className={`chip ${i.severity === 'error' ? 'bad' : i.severity === 'warning' ? 'warn' : 'info'}`} title={i.message}>
            {ISSUE_LABEL[i.code] ?? i.code}
          </span>
        ))}
        {issues.length > 3 && <span className="muted small">+{issues.length - 3}</span>}
      </div>

      {editing ? (
        <div className="cue-edit" onClick={(e) => e.stopPropagation()}>
          <textarea
            ref={area}
            autoFocus
            rows={Math.max(2, Math.ceil(draft.length / 36))}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void save()
              if (e.key === 'Escape') setEditing(false)
              e.stopPropagation()
            }}
            aria-label="Texto del subtítulo"
          />
          <div className="row">
            <button className="primary" onClick={() => void save()}>
              Guardar
            </button>
            <button onClick={split} disabled={!canSplitAt(draft, area.current?.selectionStart ?? 0)} title="Divide el subtítulo en la posición del cursor">
              Dividir en el cursor
            </button>
            <button onClick={() => setEditing(false)}>Cancelar</button>
          </div>
        </div>
      ) : (
        <p className="cue-words">
          {cue.words.map((w) => (
            <span key={w.id} className="word-wrap">
              <button
                className={`word ${w.uncertain ? 'uncertain' : ''} ${w.emphasis ? 'emphasis' : ''}`}
                title={
                  w.uncertain
                    ? `Dudosa (${Math.round((w.probability ?? 0) * 100)} % de seguridad). Clic: resaltar · ✓: confirmar`
                    : w.emphasis
                      ? 'Resaltada: clic para quitar el resalte'
                      : 'Clic para resaltar esta palabra'
                }
                onClick={(e) => {
                  e.stopPropagation()
                  void wordOp(w.id, { emphasis: !w.emphasis })
                }}
              >
                {w.text}
              </button>
              {w.uncertain && (
                <button
                  className="word-ok"
                  title="Confirmar que la palabra es correcta"
                  aria-label={`Confirmar la palabra ${w.text}`}
                  onClick={(e) => {
                    e.stopPropagation()
                    void wordOp(w.id, { uncertain: false })
                  }}
                >
                  <Check size={14} aria-hidden />
                </button>
              )}
            </span>
          ))}
        </p>
      )}

      {selected && !editing && (
        <div className="cue-tools" onClick={(e) => e.stopPropagation()}>
          <div className="row small">
            <label>
              Entrada
              <input
                value={start}
                onChange={(e) => setStart(e.target.value)}
                onBlur={(e) => commitTime('start', e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') commitTime('start', (e.target as HTMLInputElement).value)
                  e.stopPropagation()
                }}
                aria-label="Entrada (segundos)"
              />
            </label>
            <label>
              Salida
              <input
                value={end}
                onChange={(e) => setEnd(e.target.value)}
                onBlur={(e) => commitTime('end', e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') commitTime('end', (e.target as HTMLInputElement).value)
                  e.stopPropagation()
                }}
                aria-label="Salida (segundos)"
              />
            </label>
            <span className="muted">s</span>
          </div>
          <CueSpeaker
            current={cue.speaker ?? ''}
            mixed={new Set(cue.words.map((w) => w.speaker ?? '')).size > 1}
            speakers={speakers}
            onChange={(speaker) => void edit({ op: 'caption.speaker', set_id: cue.set_id, segment_id: cue.segment_id, speaker })}
          />
          {issues.map((i) => (
            <p key={i.id} className={`small ${i.severity === 'error' ? 'bad-text' : 'muted'}`}>
              • {i.message}
            </p>
          ))}
          <div className="row">
            <button onClick={() => setEditing(true)} disabled={cue.partial} title={cue.partial ? 'Este subtítulo está cortado por el montaje' : 'Editar el texto'}>
              Editar texto
            </button>
            <button onClick={() => void edit({ op: 'caption.merge', set_id: cue.set_id, segment_id: cue.segment_id })} disabled={!canMerge}>
              Unir con el siguiente
            </button>
            <button
              aria-pressed={sampled}
              className={sampled ? 'on' : ''}
              onClick={() => onToggleSample({ set_id: cue.set_id, segment_id: cue.segment_id, duration: cue.end - cue.start, speaker: cue.speaker ?? null })}
              title="Usa este subtítulo como muestra de la voz de quien habla, para guardarla y reconocerla después. Elige solo los que dice esa persona sola."
            >
              Muestra de voz
            </button>
            <button onClick={() => void reprocess()} title="Vuelve a transcribir solo este tramo (con el modelo activo)">
              Reprocesar
            </button>
            <button className="danger" onClick={() => void edit({ op: 'caption.delete', set_id: cue.set_id, segment_id: cue.segment_id })}>
              Eliminar
            </button>
          </div>
        </div>
      )}
    </li>
  )
})

const OTHER = ' otro'
const MIXED = ' varios'

/** Quién habla en el subtítulo: uno de los hablantes conocidos, otro nombre o ninguno. Cambia todas sus palabras. */
function CueSpeaker({ current, mixed, speakers, onChange }: { current: string; mixed: boolean; speakers: string[]; onChange: (speaker: string) => void }) {
  const [typing, setTyping] = useState(false)
  const [name, setName] = useState('')
  const options = current && !speakers.includes(current) ? [...speakers, current] : speakers
  const commit = () => {
    const n = name.trim()
    if (n) onChange(n)
    setTyping(false)
    setName('')
  }
  return (
    <div className="row small">
      <label title="Quién dice este subtítulo. Se cambia en todas sus palabras y se puede deshacer.">
        Hablante
        {typing ? (
          <input
            autoFocus
            value={name}
            maxLength={40}
            placeholder="Nombre"
            onChange={(e) => setName(e.target.value)}
            onBlur={commit}
            onKeyDown={(e) => {
              if (e.key === 'Enter') commit()
              if (e.key === 'Escape') setTyping(false)
              e.stopPropagation()
            }}
            aria-label="Nombre del hablante nuevo"
          />
        ) : (
          <select
            value={mixed ? MIXED : current}
            onChange={(e) => (e.target.value === OTHER ? setTyping(true) : onChange(e.target.value))}
            aria-label="Hablante del subtítulo"
          >
            {mixed && <option value={MIXED} disabled>Varios</option>}
            <option value="">Sin hablante</option>
            {options.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
            <option value={OTHER}>Otro nombre…</option>
          </select>
        )}
      </label>
    </div>
  )
}
