import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { api, bridge, del, patch, post } from '../../api/client'
import type { Proposal, ProposalList } from '../../api/phase7'
import type { CommentItem, CommentType, Job } from '../../api/types'
import { formatTimecode } from '../../shared/timebase'
import { useProject } from '../../state/project'
import { snapFrame } from '../timeline/math'
import { useEditor, usePlayerSnapshot } from '../editor/EditorContext'
import { COMMENT_STATUSES as STATUSES, COMMENT_TYPES as TYPES } from './commentLabels'
import { isActive, labelOf, statusLine } from '../jobs/jobInfo'
import { ProposalCard } from './ProposalCard'
import { AttachmentPicker, useStickerCatalog } from './AttachmentPicker'
import { attachmentLabel, canAdd, commentBody, type CommentAttachment, type CommentWithAttachment } from './attachments'

export function CommentsPanel() {
  const ed = useEditor()
  const { setError, project, jobs, media } = useProject()
  const snapshot = usePlayerSnapshot(ed.player)
  const [text, setText] = useState('')
  const [type, setType] = useState<CommentType>('general')
  const [data, setData] = useState<ProposalList | null>(null)
  const [useLlm, setUseLlm] = useState(true)
  const [batch, setBatch] = useState<Set<string>>(new Set())
  const [confirmed, setConfirmed] = useState<Set<string>>(new Set())
  const [busy, setBusy] = useState(false)
  // Lo que se lanzó desde este panel, para seguirlo hasta el final y confirmar el resultado.
  const [watched, setWatched] = useState<string[]>([])
  const [notice, setNotice] = useState<{ text: string; time?: number; tone: 'ok' | 'info' } | null>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const [attachment, setAttachment] = useState<CommentAttachment | null>(null)
  const catalog = useStickerCatalog()

  const version = project?.version
  const running = jobs.find((j) => j.type === 'feedback.interpret' && ['queued', 'running', 'cancelling'].includes(j.status))
  const lastDone = jobs.find((j) => j.type === 'feedback.interpret' && j.status === 'done')
  const failed = jobs.find((j) => j.type === 'feedback.interpret' && j.status === 'failed')

  const reload = useCallback(() => api<ProposalList>('/api/feedback/proposals').then(setData).catch(() => setData(null)), [])
  useEffect(() => {
    void reload()
  }, [reload, version, lastDone?.id])

  const guard = async (fn: () => Promise<unknown>) => {
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      void reload()
    }
  }

  const add = () =>
    guard(async () => {
      await post('/api/project/comments', commentBody(text, type, snapFrame(ed.player?.time ?? 0, ed.rate), attachment))
      setText('')
      setAttachment(null)
    })

  const latest = useMemo(() => {
    const map = new Map<string, Proposal>()
    for (const p of data?.proposals ?? []) if (p.status !== 'rejected') map.set(p.comment_id, p)
    return map
  }, [data])
  const selectedIds = [...batch].filter((id) => [...latest.values()].some((p) => p.id === id && ['proposed', 'note', 'reverted'].includes(p.status)))
  const needsConfirm = selectedIds.filter((id) => [...latest.values()].find((p) => p.id === id)?.needs_confirmation && !confirmed.has(id))
  const pending = ed.comments.filter((c) => c.status === 'pending' && !latest.has(c.id))
  const llmReady = !!data?.llm.ready

  const toggle = (set: Set<string>, id: string, on: boolean) => {
    const next = new Set(set)
    if (on) next.add(id)
    else next.delete(id)
    return next
  }
  const watch = (job: Job | null | undefined) => job && setWatched((w) => [job.id, ...w.filter((id) => id !== job.id)].slice(0, 6))
  const interpret = (ids: string[] | null) =>
    guard(async () => {
      setNotice(null)
      const res = await post<{ proposals: Proposal[]; job: Job | null; message: string | null }>('/api/feedback/interpret', { comment_ids: ids, use_llm: useLlm && llmReady })
      watch(res.job)
      if (res.message) setNotice({ text: res.message, tone: 'info' })
      else if (res.proposals.length) setNotice({ text: `${res.proposals.length} propuesta${res.proposals.length === 1 ? '' : 's'} lista${res.proposals.length === 1 ? '' : 's'}: revísala${res.proposals.length === 1 ? '' : 's'} abajo y pulsa «Aplicar».`, tone: 'info' })
    })
  const apply = (ids: string[]) =>
    guard(async () => {
      const res = await post<{ label: string; proposals: Proposal[] }>('/api/feedback/apply', { proposal_ids: ids, confirmed: ids.filter((i) => confirmed.has(i)) })
      setBatch(new Set())
      const times = res.proposals.map((p) => ed.comments.find((c) => c.id === p.comment_id)?.time).filter((t): t is number => t !== undefined)
      setNotice({ text: `Aplicado: ${res.label}. Se deshace con Ctrl+Z o «Revertir».`, time: times.length ? Math.min(...times) : undefined, tone: 'ok' })
    })
  const preview = (ids: string[]) =>
    guard(async () => {
      watch(await post<Job>('/api/feedback/preview', { proposal_ids: ids }))
    })
  const activity = watched.map((id) => jobs.find((j) => j.id === id)).filter((j): j is Job => !!j)

  return (
    <section className="side-panel comments">
      <div className="panel-head">
        <h2>Comentarios</h2>
        <span className="muted small">{ed.comments.length}</span>
      </div>
      <p className="muted small">
        Reproduce, detente donde quieras y anota el cambio. El comentario queda anclado al contenido, no al segundo: si mueves o
        recortas clips, sigue señalando lo mismo. También puedes escribirlos, editarlos y moverlos en la franja «Comentarios» de la
        línea de tiempo (clic para añadir, clic derecho para más opciones).
      </p>
      <textarea
        ref={input}
        value={text}
        placeholder="p. ej. Acorta esta pausa, pero conserva la frase completa"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && canAdd(text, attachment)) void add()
          e.stopPropagation()
        }}
        rows={3}
        aria-label="Texto del comentario"
      />
      <AttachmentPicker value={attachment} onChange={setAttachment} />
      <div className="row">
        <select value={type} onChange={(e) => setType(e.target.value as CommentType)} aria-label="Tipo de cambio">
          {Object.entries(TYPES).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        <button className="primary" disabled={!canAdd(text, attachment)} onClick={() => void add()} title="Ctrl+Intro">
          Añadir en {formatTimecode(snapshot.time, ed.rate)}
        </button>
      </div>

      <div className="batch-bar">
        <div className="row wrap">
          <button className="primary" disabled={pending.length === 0 || !!running} onClick={() => void interpret(null)}>
            Interpretar pendientes ({pending.length})
          </button>
          <label className="check" title={llmReady ? '' : 'Instala el modelo de lenguaje desde «Modelos de IA».'}>
            <input type="checkbox" checked={useLlm && llmReady} disabled={!llmReady} onChange={(e) => setUseLlm(e.target.checked)} />
            Usar el modelo local si las reglas no entienden
          </label>
        </div>
        {running && !watched.includes(running.id) && (
          <div className="row small">
            <progress max={1} value={running.progress} />
            <span>{Math.round(running.progress * 100)} %</span>
            <span className="muted">{running.message}</span>
          </div>
        )}
        {activity.map((j) => (
          <JobProgress key={j.id} job={j} jobs={jobs} />
        ))}
        {notice && (
          <div className={`banner small ${notice.tone === 'ok' ? 'ok' : 'info'}`} role="status">
            {notice.text}{' '}
            {notice.time !== undefined && (
              <button className="link" onClick={() => ed.actions.seek(notice.time!)}>
                Ir al cambio ({formatTimecode(notice.time, ed.rate)})
              </button>
            )}
          </div>
        )}
        {failed && !running && !watched.includes(failed.id) && <div className="banner error small">{failed.error?.user_message}</div>}
        {selectedIds.length > 0 && (
          <div className="row wrap">
            <strong className="small">{selectedIds.length} en el lote</strong>
            <span className="spacer" />
            <button onClick={() => void preview(selectedIds)}>Vista previa del lote</button>
            <button className="primary" disabled={busy || needsConfirm.length > 0} title={needsConfirm.length ? 'Confirma los cambios que lo piden' : ''} onClick={() => { setBusy(true); void apply(selectedIds).finally(() => setBusy(false)) }}>
              Aplicar lote
            </button>
          </div>
        )}
        <p className="muted small">
          Nada cambia hasta que aplicas. Un lote es un solo paso: «Deshacer» (o «Revertir») lo devuelve todo, comentarios incluidos.
        </p>
      </div>

      <ul className="comment-list">
        {ed.comments.map((c: CommentItem) => {
          const p = latest.get(c.id)
          return (
            <li key={c.id} className={`comment ${c.status}`}>
              <div className="row">
                <button className="link time" onClick={() => ed.actions.seek(c.time)} title="Ir a este punto">
                  {formatTimecode(c.time, ed.rate)}
                </button>
                <span className="chip info">{TYPES[c.type]}</span>
                {c.orphaned && (
                  <span className="chip warn" title="La sección señalada se eliminó del montaje">
                    Sección eliminada
                  </span>
                )}
                <span className="spacer" />
                {!p && c.status === 'pending' && !c.orphaned && (
                  <button onClick={() => void interpret([c.id])} disabled={!!running}>
                    Interpretar
                  </button>
                )}
                <button className="icon" aria-label="Eliminar comentario" title="Eliminar"
                  onClick={() => void guard(() => del(`/api/project/comments/${c.id}`))}>
                  <X size={14} aria-hidden />
                </button>
              </div>
              <p className="comment-text">{c.text}</p>
              {(c as CommentWithAttachment).attachment && (
                <p className="attach-chip small">{attachmentLabel((c as CommentWithAttachment).attachment!, media, catalog)}</p>
              )}
              {c.result && <p className="muted small">Resultado: {c.result}</p>}
              {p && (
                <ProposalCard
                  p={p}
                  selected={batch.has(p.id)}
                  confirmed={confirmed.has(p.id)}
                  onSelect={(on) => setBatch(toggle(batch, p.id, on))}
                  onConfirm={(on) => setConfirmed(toggle(confirmed, p.id, on))}
                  onRevise={(intent, params) => guard(() => patch(`/api/feedback/proposals/${p.id}`, { intent, params }))}
                  onApply={() => void apply([p.id])}
                  onPreview={() => void preview([p.id])}
                  onReject={() => void guard(() => post(`/api/feedback/proposals/${p.id}/reject`))}
                  onRevert={() => void guard(() => post(`/api/feedback/proposals/${p.id}/revert`))}
                />
              )}
              <select
                value={c.status}
                onChange={(e) => void guard(() => patch(`/api/project/comments/${c.id}`, { status: e.target.value }))}
                aria-label="Estado del comentario"
              >
                {Object.entries(STATUSES).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </li>
          )
        })}
        {ed.comments.length === 0 && <li className="muted small">Todavía no hay comentarios.</li>}
      </ul>
    </section>
  )
}

/** Un trabajo lanzado desde el panel: barra, a quién espera si está en cola y cómo acabó. */
function JobProgress({ job, jobs }: { job: Job; jobs: Job[] }) {
  const path = (job.result as { path?: string } | null)?.path
  const reveal = bridge().revealPath
  const preview = job.type === 'render.export'
  return (
    <div className={`job-progress small ${job.status}`} data-testid="comment-job">
      <div className="row">
        <strong>{preview ? 'Vista previa' : labelOf(job)}</strong>
        <span className="spacer" />
        {isActive(job) && <span>{Math.round(job.progress * 100)} %</span>}
      </div>
      {isActive(job) && <progress max={1} value={job.progress} aria-label={labelOf(job)} />}
      <div className={job.status === 'failed' ? 'bad-text' : 'muted'}>
        {job.status === 'done' && preview ? 'Lista: se guardó en la carpeta de exportaciones.' : job.status === 'done' && !preview ? 'Listo: las propuestas están abajo.' : statusLine(job, jobs)}
        {job.status === 'done' && path && reveal && (
          <>
            {' '}
            <button className="link" onClick={() => void reveal(path)}>
              Mostrar el archivo
            </button>
          </>
        )}
      </div>
    </div>
  )
}
