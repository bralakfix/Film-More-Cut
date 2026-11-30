// Franja «Comentarios» entre la regla y las pistas: los comentarios se escriben, editan y mueven al ritmo de la línea
// de tiempo. Clic en la franja: comentario nuevo ahí; arrastrar en ella: comentario sobre ese tramo. Clic en una burbuja: ir a ese punto; doble clic: editarlo;
// arrastrarla: moverlo (se vuelve a anclar al contenido de su nuevo instante). Clic derecho: el resto de opciones.
import { Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { del, patch, post } from '../../api/client'
import type { CommentItem, CommentStatus, CommentType } from '../../api/types'
import { ContextMenu, type MenuEntry } from '../../shared/ContextMenu'
import { framesToFlicks, formatTimecode } from '../../shared/timebase'
import { formatSeconds, parseSeconds } from '../captions/helpers'
import { useProject } from '../../state/project'
import { useEditor, usePlayerSnapshot, type CommentEditorTarget } from '../editor/EditorContext'
import { COMMENT_STATUSES, COMMENT_TYPES } from '../review/commentLabels'
import { draggedTime, groupBubbles, layoutBubbles, popoverLeft, type BubbleGroup } from './commentLaneMath'
import { flicksToPx, snapFrame, snapTargets, snapTime } from './math'

const POP_W = 300
const POP_H = 190
/** Color de la etiqueta de estado, el mismo que su burbuja. */
const STATUS_CHIP: Record<CommentStatus, string> = { pending: 'warn', processed: 'info', accepted: 'ok', rejected: 'off' }

interface Props {
  headerWidth: number
  laneWidth: number
  height: number
  open: boolean
  onToggle: () => void
  /** Instante (flicks) bajo una coordenada X de la ventana. */
  xToTime: (clientX: number) => number
  /** Distancia del imán en flicks (0 si está apagado). */
  threshold: number
}

export function CommentLane({ headerWidth, laneWidth, height, open, onToggle, xToTime, threshold }: Props) {
  const { setError, refresh } = useProject()
  const ed = useEditor()
  const { comments, zoom, rate, tracks, markers, commentEditor, setCommentEditor, player } = ed
  const playhead = snapFrame(usePlayerSnapshot(player).time, rate)
  const lane = useRef<HTMLDivElement>(null)
  const [menu, setMenu] = useState<{ x: number; y: number; items: MenuEntry[] } | null>(null)
  const [drag, setDrag] = useState<{ id: string; time: number } | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  // Tramo que se está marcando al arrastrar en la franja (comentario nuevo sobre un tramo).
  const [span, setSpan] = useState<{ start: number; end: number } | null>(null)

  const run = useCallback(
    async (fn: () => Promise<unknown>): Promise<boolean> => {
      setError(null)
      try {
        await fn()
        await refresh()
        return true
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e))
        return false
      }
    },
    [setError, refresh],
  )
  const update = (c: CommentItem, body: Record<string, unknown>) => run(() => patch(`/api/project/comments/${c.id}`, body))
  const remove = (c: CommentItem) =>
    void run(() => del(`/api/project/comments/${c.id}`)).then((ok) => {
      if (ok && commentEditor?.id === c.id) setCommentEditor(null)
    })

  // El imán pega a bordes de clips, cabezal, marcadores y a los demás comentarios.
  const targetsFor = (exclude: string | null) =>
    threshold > 0
      ? [...snapTargets(tracks, new Set(), player?.time ?? 0), ...markers.map((m) => m.time), ...comments.filter((c) => c.id !== exclude).map((c) => c.time)]
      : []
  const timeAt = (clientX: number) => snapFrame(snapTime(xToTime(clientX), targetsFor(null), threshold), rate)

  const openNew = (time: number, duration = 0) => {
    player?.pause()
    ed.actions.seek(time)
    setCommentEditor({ id: null, time, ...(duration > 0 ? { duration } : {}) })
  }

  // Clic: comentario en ese instante. Arrastrar: comentario sobre el tramo marcado.
  const onLaneDown = (e: React.PointerEvent) => {
    if (e.button !== 0 || e.target !== e.currentTarget) return
    // Sin esto, el clic devolvería el foco a la página y el editor que se abre no podría recibir el texto.
    e.preventDefault()
    if (!open) return onToggle()
    const startX = e.clientX
    const t0 = timeAt(startX)
    let t1 = t0
    let moved = false
    const onMove = (ev: PointerEvent) => {
      if (!moved && Math.abs(ev.clientX - startX) < 4) return
      moved = true
      t1 = timeAt(ev.clientX)
      setSpan({ start: Math.min(t0, t1), end: Math.max(t0, t1) })
    }
    const onUp = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      setSpan(null)
      const [a, b] = [Math.min(t0, t1), Math.max(t0, t1)]
      if (moved && b - a >= framesToFlicks(1, rate)) openNew(a, b - a)
      else openNew(t0)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }
  const openEdit = (c: CommentItem) => {
    setSelected(c.id)
    player?.pause()
    ed.actions.seek(c.time)
    setCommentEditor({ id: c.id, time: c.time })
  }

  const onBubbleDown = (e: React.PointerEvent, c: CommentItem) => {
    if (e.button !== 0) return
    e.stopPropagation()
    e.preventDefault()
    ;(e.currentTarget as HTMLElement).focus()
    setSelected(c.id)
    const startX = e.clientX
    const targets = targetsFor(c.id)
    let moved = false
    let time = c.time
    const onMove = (ev: PointerEvent) => {
      if (!moved && Math.abs(ev.clientX - startX) < 3) return
      moved = true
      time = draggedTime(c.time, ev.clientX - startX, zoom, rate, targets, threshold)
      setDrag({ id: c.id, time })
    }
    const onUp = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      setDrag(null)
      if (!moved) ed.actions.seek(c.time)
      else if (time !== c.time) {
        void update(c, { time }).then((ok) => {
          if (ok && commentEditor?.id === c.id) setCommentEditor({ id: c.id, time })
        })
      }
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

  const bubbleMenu = (c: CommentItem): MenuEntry[] => [
    { label: 'Editar…', shortcut: 'Intro', onSelect: () => openEdit(c) },
    { label: 'Ir a este punto', onSelect: () => ed.actions.seek(c.time) },
    { label: 'Mover al cabezal', disabled: playhead === c.time, onSelect: () => void update(c, { time: playhead }) },
    'separator',
    {
      label: 'Tipo',
      items: (Object.entries(COMMENT_TYPES) as [CommentType, string][]).map(([id, label]) => ({
        label, checked: c.type === id, onSelect: () => c.type !== id && void update(c, { type: id }),
      })),
    },
    {
      label: 'Estado',
      items: (Object.entries(COMMENT_STATUSES) as [CommentStatus, string][]).map(([id, label]) => ({
        label, checked: c.status === id, onSelect: () => c.status !== id && void update(c, { status: id }),
      })),
    },
    { label: 'Interpretar con la IA…', onSelect: ed.actions.openCommentsPanel },
    'separator',
    { label: 'Eliminar', shortcut: 'Supr', danger: true, onSelect: () => remove(c) },
  ]
  const laneMenu = (time: number): MenuEntry[] => [
    { label: `Añadir un comentario aquí (${formatTimecode(time, rate)})`, onSelect: () => openNew(time) },
    { label: 'Añadir un comentario en el cabezal', onSelect: ed.actions.addCommentAtPlayhead },
    'separator',
    { label: 'Abrir el panel de comentarios', onSelect: ed.actions.openCommentsPanel },
    { label: open ? 'Plegar la franja' : 'Desplegar la franja', onSelect: onToggle },
  ]

  const bubbles = layoutBubbles(
    comments.map((c) => (drag?.id === c.id ? { ...c, time: drag.time } : c)),
    zoom,
  )
  const groups = groupBubbles(bubbles, drag?.id ?? null)
  /** Estado que pinta un grupo: «pendiente» si alguno lo está; si no, el del primero. */
  const groupStatus = (g: BubbleGroup) => (g.items.some((b) => b.comment.status === 'pending') ? 'pending' : g.items[0].comment.status)
  /** Lista de un grupo: cada comentario con su menú de siempre (editar, ir, mover al cabezal, tipo, estado, eliminar). */
  const openGroup = (el: HTMLElement, g: BubbleGroup, x?: number, y?: number) => {
    const r = el.getBoundingClientRect()
    setMenu({
      x: x ?? r.left,
      y: y ?? r.bottom + 2,
      items: g.items.map(({ comment: c }) => ({
        label: `${formatTimecode(c.time, rate)} · ${COMMENT_TYPES[c.type]} · ${c.text.length > 40 ? `${c.text.slice(0, 39)}…` : c.text}`,
        checked: selected === c.id,
        items: bubbleMenu(c),
      })),
    })
  }

  const singleBubble = (c: CommentItem, x: number, labelPx: number) => (
    <Fragment key={c.id}>
      <button
        className={`comment-bubble ${c.status} ${c.orphaned ? 'orphan' : ''} ${selected === c.id ? 'selected' : ''} ${drag?.id === c.id ? 'dragging' : ''} ${open ? '' : 'mini'}`}
        style={{ left: x }}
        data-testid="comment-bubble"
        title={`${formatTimecode(c.time, rate)}${c.duration ? ` – ${formatTimecode(c.time + c.duration, rate)}` : ''} · ${COMMENT_TYPES[c.type]} · ${COMMENT_STATUSES[c.status]}${c.orphaned ? ' · su sección ya no está en el montaje' : ''}\n${c.text}\nDoble clic: editar · arrastrar: mover · clic derecho: opciones`}
        aria-label={`Comentario en ${formatTimecode(c.time, rate)}: ${c.text}`}
        onPointerDown={(e) => onBubbleDown(e, c)}
        onDoubleClick={() => openEdit(c)}
        onContextMenu={(e) => {
          e.preventDefault()
          e.stopPropagation()
          setSelected(c.id)
          setMenu({ x: e.clientX, y: e.clientY, items: bubbleMenu(c) })
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === 'F2') openEdit(c)
          else if (e.key === 'Delete' || e.key === 'Backspace') remove(c)
          else return
          e.preventDefault()
          e.stopPropagation()
        }}
      >
        <span className="dot" aria-hidden />
        {drag?.id === c.id && <span className="comment-drag-time">{formatTimecode(drag.time, rate)}</span>}
      </button>
      {/* El texto no recibe clics: lo que hay debajo sigue siendo la franja (se puede comentar justo después). */}
      {open && labelPx > 0 && (
        <span className="comment-label" style={{ left: x + 9, maxWidth: labelPx }} aria-hidden>
          {c.text}
        </span>
      )}
    </Fragment>
  )

  // Varias burbujas que a esta escala se pisarían: una con el número; al pulsarla, la lista para elegir cada comentario.
  const groupBubble = (g: BubbleGroup) => (
    <Fragment key={`g-${g.items[0].comment.id}`}>
      <button
        className={`comment-bubble group ${groupStatus(g)} ${g.items.some((b) => b.comment.id === selected) ? 'selected' : ''} ${open ? '' : 'mini'}`}
        style={{ left: g.x }}
        data-testid="comment-group"
        title={`${g.items.length} comentarios juntos a esta escala (acerca la línea de tiempo para separarlos)\n${g.items.map((b) => `${formatTimecode(b.comment.time, rate)} · ${b.comment.text}`).join('\n')}\nClic: elegir uno`}
        aria-label={`${g.items.length} comentarios desde ${formatTimecode(g.items[0].comment.time, rate)}: abrir la lista`}
        aria-haspopup="menu"
        onPointerDown={(e) => {
          if (e.button !== 0) return
          e.stopPropagation() // no es un clic en la franja (no abre un comentario nuevo)
          e.preventDefault()
        }}
        onClick={(e) => openGroup(e.currentTarget, g)}
        onContextMenu={(e) => {
          e.preventDefault()
          e.stopPropagation()
          openGroup(e.currentTarget, g, e.clientX, e.clientY)
        }}
      >
        <span className="dot" aria-hidden>
          {g.items.length}
        </span>
      </button>
      {open && g.labelPx > 0 && (
        <span className="comment-label" style={{ left: g.x + 9, maxWidth: g.labelPx }} aria-hidden>
          {g.items.length} comentarios
        </span>
      )}
    </Fragment>
  )

  const pending = comments.filter((c) => c.status === 'pending').length
  const editing = commentEditor && (commentEditor.id === null || comments.some((c) => c.id === commentEditor.id)) ? commentEditor : null

  return (
    <div className="tl-row tl-comment-row" style={{ height }}>
      <div className="tl-header-wrap" style={{ width: headerWidth }}>
        <div className="tl-header comment-head">
          <button className="icon" onClick={onToggle} aria-expanded={open} aria-label={open ? 'Plegar la franja de comentarios' : 'Desplegar la franja de comentarios'}>
            {open ? '▾' : '▸'}
          </button>
          <span className="tl-title">Comentarios</span>
          {pending > 0 && <span className="count" title="Comentarios pendientes">{pending}</span>}
          {open && (
            <button onClick={ed.actions.addCommentAtPlayhead} title="Añadir un comentario en el cabezal" aria-label="Añadir un comentario en el cabezal">
              +
            </button>
          )}
        </div>
      </div>
      <div
        ref={lane}
        className={`tl-lane comments ${open ? '' : 'folded'}`}
        style={{ width: laneWidth }}
        title={open ? 'Clic: añadir un comentario aquí · arrastrar: comentario sobre un tramo · clic derecho: más opciones' : undefined}
        onPointerDown={onLaneDown}
        onContextMenu={(e) => {
          if (e.target !== e.currentTarget) return
          e.preventDefault()
          setMenu({ x: e.clientX, y: e.clientY, items: laneMenu(timeAt(e.clientX)) })
        }}
      >
        {span && <div className="comment-range drafting" style={{ left: flicksToPx(span.start, zoom), width: Math.max(2, flicksToPx(span.end - span.start, zoom)) }} aria-hidden />}
        {open && bubbles.map(({ comment: c, x, rangePx }) => rangePx > 0 && <div key={`r-${c.id}`} className={`comment-range ${c.status}`} style={{ left: x, width: rangePx }} aria-hidden />)}
        {groups.map((g) => (g.items.length > 1 ? groupBubble(g) : singleBubble(g.items[0].comment, g.x, g.labelPx)))}
      </div>
      {menu && <ContextMenu x={menu.x} y={menu.y} items={menu.items} onClose={() => setMenu(null)} />}
      {editing && (
        <CommentEditor
          key={editing.id ?? `new-${editing.time}`}
          target={editing}
          comment={comments.find((c) => c.id === editing.id) ?? null}
          lane={lane}
          x={flicksToPx(editing.time, zoom)}
          onClose={() => setCommentEditor(null)}
          onSave={async (text, type, duration) => {
            const c = comments.find((x) => x.id === editing.id)
            const ok = c
              ? await update(c, {
                  ...(text !== c.text ? { text } : {}),
                  ...(type !== c.type ? { type } : {}),
                  ...(duration !== (c.duration ?? 0) ? { duration } : {}),
                })
              : await run(() => post('/api/project/comments', { text, type, time: editing.time, duration }))
            if (ok) setCommentEditor(null)
          }}
          onDelete={(c) => remove(c)}
        />
      )}
    </div>
  )
}

/** Editor flotante de un comentario, junto a su burbuja: texto y tipo (Ctrl+Intro guarda, Esc cancela). */
function CommentEditor({ target, comment, lane, x, onClose, onSave, onDelete }: {
  target: CommentEditorTarget
  comment: CommentItem | null
  lane: React.RefObject<HTMLDivElement | null>
  x: number
  onClose: () => void
  onSave: (text: string, type: CommentType, duration: number) => Promise<void>
  onDelete: (c: CommentItem) => void
}) {
  const { rate } = useEditor()
  const [text, setText] = useState(comment?.text ?? '')
  const [type, setType] = useState<CommentType>(comment?.type ?? 'general')
  const [length, setLength] = useState(formatSeconds(comment?.duration ?? target.duration ?? 0))
  const duration = length.trim() ? parseSeconds(length) : 0
  const [busy, setBusy] = useState(false)
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null)
  const area = useRef<HTMLTextAreaElement>(null)
  const focused = useRef(false)

  // El foco va al texto cuando el editor ya está colocado (oculto mientras tanto, no admitiría el foco).
  useEffect(() => {
    if (!pos || focused.current) return
    focused.current = true
    area.current?.focus()
  }, [pos])

  // Bajo la franja, a la altura de la burbuja; se recoloca al desplazar la línea de tiempo o la ventana.
  useLayoutEffect(() => {
    const place = () => {
      const r = lane.current?.getBoundingClientRect()
      if (!r) return
      const below = r.bottom + 4
      setPos({
        left: popoverLeft(r.left + x, POP_W, 0, window.innerWidth),
        top: below + POP_H > window.innerHeight ? Math.max(4, r.top - POP_H - 4) : below,
      })
    }
    place()
    window.addEventListener('scroll', place, true)
    window.addEventListener('resize', place)
    return () => {
      window.removeEventListener('scroll', place, true)
      window.removeEventListener('resize', place)
    }
  }, [lane, x])

  const unchanged = comment !== null && text.trim() === comment.text && type === comment.type && duration === (comment.duration ?? 0)
  const save = async () => {
    if (!text.trim() || busy || duration === null) return
    if (unchanged) return onClose()
    setBusy(true)
    try {
      await onSave(text.trim(), type, duration)
    } finally {
      setBusy(false)
    }
  }

  return createPortal(
    <div
      className="comment-pop"
      role="dialog"
      aria-label={comment ? 'Editar comentario' : 'Nuevo comentario'}
      style={pos ?? { visibility: 'hidden' }}
      onKeyDown={(e) => {
        e.stopPropagation()
        if (e.key === 'Escape') onClose()
        else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void save()
      }}
    >
      <div className="row small">
        <strong>{comment ? 'Comentario' : 'Nuevo comentario'}</strong>
        <span className="muted">
          en {formatTimecode(comment?.time ?? target.time, rate)}
          {duration ? ` – ${formatTimecode((comment?.time ?? target.time) + duration, rate)}` : ''}
        </span>
        <span className="spacer" />
        {comment && <span className={`chip ${STATUS_CHIP[comment.status]}`}>{COMMENT_STATUSES[comment.status]}</span>}
      </div>
      <textarea
        ref={area}
        rows={3}
        maxLength={2000}
        value={text}
        placeholder="p. ej. Acorta esta pausa, pero conserva la frase completa"
        onChange={(e) => setText(e.target.value)}
        aria-label="Texto del comentario"
      />
      <div className="row">
        <select value={type} onChange={(e) => setType(e.target.value as CommentType)} aria-label="Tipo de cambio">
          {(Object.entries(COMMENT_TYPES) as [CommentType, string][]).map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>
        <label className="small" title="Tramo que señala el comentario desde su instante (0: un punto). También se marca arrastrando en la franja.">
          Dura
          <input value={length} onChange={(e) => setLength(e.target.value)} style={{ width: 48 }} aria-label="Duración del comentario (segundos)" aria-invalid={duration === null} />
          s
        </label>
        <span className="spacer" />
        {comment && (
          <button className="danger" onClick={() => onDelete(comment)}>
            Eliminar
          </button>
        )}
        <button onClick={onClose}>Cancelar</button>
        <button className="primary" disabled={!text.trim() || busy || duration === null} onClick={() => void save()} title="Ctrl+Intro">
          Guardar
        </button>
      </div>
      <p className="muted small">Ctrl+Intro guarda · Esc cancela · arrastra la burbuja para moverlo</p>
    </div>,
    document.body,
  )
}
