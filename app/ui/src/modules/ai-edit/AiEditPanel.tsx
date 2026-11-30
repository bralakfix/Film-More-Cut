import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, del, patch, post } from '../../api/client'
import type { AiCategory, AiOp, AiPlan, AiPlanHead, AiStatus, Job } from '../../api/types'
import { Chip } from '../../shared/Chip'
import { fileName } from '../../shared/media'
import { useApi } from '../../shared/useApi'
import { useProject } from '../../state/project'
import { useEditor } from '../editor/EditorContext'
import { AnalyzeBox } from './AnalyzeBox'
import { OpRow } from './OpRow'
import {
  CATEGORIES, CATEGORY_LABEL, acceptedRanges, filterOps, formatClock, formatDuration, selectionSummary, suggestedIds,
} from './helpers'

interface ApplyResult {
  applied: number
  removed_s: number
  timeline_before_s: number
  timeline_after_s: number
}

/** Edición asistida por IA: analizar la voz, revisar cada cambio propuesto y aplicarlos como una operación deshacible. */
export function AiEditPanel() {
  const ed = useEditor()
  const { project, jobs, setError } = useProject()
  const status = useApi<AiStatus>('/api/ai/status')
  const plans = useApi<{ plans: AiPlanHead[] }>('/api/ai/plans')
  const [plan, setPlan] = useState<AiPlan | null>(null)
  const [cats, setCats] = useState<ReadonlySet<AiCategory>>(new Set(CATEGORIES))
  const [minConf, setMinConf] = useState(0)
  const [onlyReview, setOnlyReview] = useState(false)
  const [previewCuts, setPreviewCuts] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const loadPlan = useCallback(
    async (id: string) => {
      try {
        setPlan(await api<AiPlan>(`/api/ai/plans/${id}`))
      } catch (e) {
        setPlan(null)
        setError(e instanceof Error ? e.message : String(e))
      }
    },
    [setError],
  )

  // Cuando termina un análisis, se abre el plan nuevo.
  const lastAnalysis = jobs.find((j) => j.type === 'ai.analyze' && j.status === 'done')
  const lastPlanId = (lastAnalysis?.result as { plan_id?: string | null } | null)?.plan_id ?? null
  useEffect(() => {
    if (!lastPlanId) return
    void plans.reload()
    void loadPlan(lastPlanId)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lastPlanId])
  useEffect(() => {
    if (!plan && plans.data?.plans[0] && !lastPlanId) void loadPlan(plans.data.plans[0].id)
  }, [plan, plans.data, lastPlanId, loadPlan])
  // El proyecto cambió (aplicar, deshacer, editar): se recalcula dónde cae cada cambio en el montaje.
  useEffect(() => {
    if (plan) void loadPlan(plan.id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project?.version])

  const reviewBelow = plan?.analysis.config.review_below ?? 0.6
  const ops = plan?.operations ?? []
  const locked = plan?.state === 'applied'
  const visible = useMemo(
    () => filterOps(ops, { categories: cats, minConfidence: minConf, onlyReview, reviewBelow }),
    [ops, cats, minConf, onlyReview, reviewBelow],
  )
  const sel = useMemo(() => selectionSummary(ops, reviewBelow), [ops, reviewBelow])
  const ranges = useMemo(() => (plan ? acceptedRanges(ops, plan.timeline) : []), [plan, ops])

  // Bandas de corte en la línea de tiempo y vista previa «saltando» lo aceptado.
  useEffect(() => {
    if (!plan || locked) {
      ed.setAiCuts([])
      return
    }
    ed.setAiCuts(ops.flatMap((o) => (plan.timeline[o.id] ?? []).map(([start, end]) => ({ id: o.id, start, end, accepted: o.status === 'accepted' }))))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plan, locked])
  useEffect(() => {
    ed.player?.setSkipRanges(previewCuts && !locked ? ranges : [])
    return () => ed.player?.setSkipRanges([])
  }, [ed.player, previewCuts, locked, ranges])
  useEffect(() => () => ed.setAiCuts([]), []) // eslint-disable-line react-hooks/exhaustive-deps

  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      if (plan) void loadPlan(plan.id)
    } finally {
      setBusy(false)
    }
  }

  const decide = (ids: string[], statusTo: 'accepted' | 'rejected' | 'proposed') => {
    if (!plan || ids.length === 0) return
    const set = new Set(ids)
    setPlan({ ...plan, operations: plan.operations.map((o) => (set.has(o.id) ? { ...o, status: statusTo } : o)) }) // optimista
    void run(async () => {
      await patch(`/api/ai/plans/${plan.id}/status`, { statuses: Object.fromEntries(ids.map((id) => [id, statusTo])) })
    })
  }

  const apply = () =>
    run(async () => {
      if (!plan) return
      const r = await post<ApplyResult>(`/api/ai/plans/${plan.id}/apply`, {})
      setNotice(
        `Se aplicaron ${r.applied} cambios: el montaje pasó de ${formatDuration(r.timeline_before_s)} a ${formatDuration(r.timeline_after_s)} ` +
          `(−${formatDuration(r.removed_s)}). Es una sola operación: Ctrl+Z la deshace entera.`,
      )
      setPreviewCuts(false)
      await plans.reload()
    })

  const review = () =>
    run(async () => {
      if (!plan) return
      const ids = ops.filter((o) => o.status === 'accepted').map((o) => o.id)
      await post<Job>(`/api/ai/plans/${plan.id}/review-render`, { op_ids: ids })
      setNotice('Renderizando la versión de revisión (540p) con los cambios aceptados; no modifica tu proyecto. Cuando termine, la encuentras en Exportar → Exportaciones anteriores.')
    })

  const toggleCat = (c: AiCategory) => {
    const next = new Set(cats)
    if (next.has(c)) next.delete(c)
    else next.add(c)
    setCats(next)
  }

  const media = plan ? ed.mediaById.get(plan.media_id) : undefined
  const sum = plan?.analysis.summary

  return (
    <section className="side-panel ai-panel">
      <div className="panel-head">
        <h2>Edición con IA</h2>
      </div>
      <p className="muted small">La IA solo propone: nada cambia en tu proyecto hasta que aceptas y aplicas, y todo se puede deshacer.</p>
      {status.data ? <AnalyzeBox status={status.data} /> : <p className="muted small">Comprobando los modelos…</p>}

      {notice && (
        <div className="banner small" role="status">
          {notice}{' '}
          <button className="link" onClick={() => setNotice(null)}>
            Cerrar
          </button>
        </div>
      )}

      {plan && sum && (
        <>
          <hr />
          <div className="row">
            <strong>Plan de {media ? fileName(media.path) : (plan.analysis.media ?? 'medio')}</strong>
            {plan.state === 'applied' && <Chip text="Aplicado" tone="ok" />}
            {plan.state === 'reverted' && <Chip text="Deshecho" tone="warn" />}
            <span className="spacer" />
            <button
              className="link"
              onClick={() => {
                if (window.confirm('¿Borrar este plan? El proyecto no cambia.')) {
                  void run(async () => {
                    await del(`/api/ai/plans/${plan.id}`)
                    setPlan(null)
                    await plans.reload()
                  })
                }
              }}
            >
              Borrar plan
            </button>
          </div>
          {plans.data && plans.data.plans.length > 1 && (
            <label className="select-field">
              Plan
              <select value={plan.id} onChange={(e) => void loadPlan(e.target.value)}>
                {plans.data.plans.map((p) => (
                  <option key={p.id} value={p.id}>
                    {new Date(p.created_at).toLocaleString('es-MX')} · {p.analysis.summary.operations} cambios
                  </option>
                ))}
              </select>
            </label>
          )}
          <p className="small">
            <strong>{sum.operations}</strong> cambios propuestos: se quitarían <strong>{formatDuration(sum.removed_seconds)}</strong> de{' '}
            {formatDuration(plan.analysis.duration_s)} ({formatDuration(sum.confident_seconds)} con confianza alta).{' '}
            {sum.needs_review > 0 && <span className="warn-text">{sum.needs_review} para revisar.</span>}
          </p>
          <p className="muted small">
            {(Object.keys(sum.by_category) as AiCategory[]).map((c) => `${sum.by_category[c]} ${CATEGORY_LABEL[c].toLowerCase()}${(sum.by_category[c] ?? 0) > 1 ? 's' : ''}`).join(' · ')}
            {plan.analysis.llm?.asked ? ` · el modelo de lenguaje opinó sobre ${plan.analysis.llm.applied} casos dudosos` : ''}
            {plan.analysis.llm?.skipped ? ` · ${plan.analysis.llm.skipped}` : ''}
            {!plan.analysis.audio_confirmed ? ' · sin confirmación del audio' : ''}
          </p>

          {plan.analysis.warnings?.map((w) => (
            <div key={w} className="banner small warn-banner" role="alert">
              {w}
            </div>
          ))}

          {plan.insights.summary && (
            <details className="ai-insights">
              <summary>Resumen y títulos sugeridos</summary>
              <p className="small">{plan.insights.summary}</p>
              <ul className="small">
                {plan.insights.titles?.map((t) => (
                  <li key={t}>
                    {t}{' '}
                    <button className="link" onClick={() => void navigator.clipboard?.writeText(t)}>
                      copiar
                    </button>
                  </li>
                ))}
              </ul>
              {plan.insights.topics?.map((t) => (
                <p key={t.start} className="muted small">
                  <strong>{formatClock(t.start)}</strong> {t.topic}: {t.summary}
                </p>
              ))}
              <p className="muted small">Generado por el modelo de lenguaje: puede equivocarse. Revísalo antes de usarlo.</p>
            </details>
          )}

          <div className="ai-filters" role="group" aria-label="Filtros">
            {CATEGORIES.map((c) => (
              <button key={c} className={cats.has(c) ? 'on' : ''} aria-pressed={cats.has(c)} onClick={() => toggleCat(c)}>
                {CATEGORY_LABEL[c]}
                {sum.by_category[c] ? ` (${sum.by_category[c]})` : ''}
              </button>
            ))}
            <label className="check">
              <input type="checkbox" checked={onlyReview} onChange={(e) => setOnlyReview(e.target.checked)} />
              Solo para revisar
            </label>
            <label className="range">
              Confianza ≥ {Math.round(minConf * 100)} %
              <input type="range" min={0} max={0.95} step={0.05} value={minConf} onChange={(e) => setMinConf(Number(e.target.value))} aria-label="Confianza mínima" />
            </label>
          </div>

          {!locked && (
            <div className="row small ai-bulk">
              <button onClick={() => decide(suggestedIds(visible, reviewBelow), 'accepted')} title="Acepta los pendientes con confianza suficiente; no toca los de revisión">
                Aceptar los seguros
              </button>
              <button onClick={() => decide(visible.filter((o) => o.status !== 'rejected').map((o) => o.id), 'rejected')}>Rechazar visibles</button>
              <button onClick={() => decide(ops.map((o) => o.id), 'proposed')}>Restablecer</button>
            </div>
          )}

          <ol className="ai-ops">
            {visible.map((op: AiOp) => (
              <OpRow
                key={op.id}
                op={op}
                ranges={plan.timeline[op.id] ?? []}
                reviewBelow={reviewBelow}
                locked={locked}
                onDecide={(s) => decide([op.id], s)}
                onGo={() => {
                  const r = plan.timeline[op.id]?.[0]
                  if (r) ed.actions.seek(Math.max(0, r[0] - 0.8 * 705_600_000))
                }}
              />
            ))}
            {visible.length === 0 && <li className="muted small">Ningún cambio cumple los filtros.</li>}
          </ol>

          <div className="ai-apply">
            {!locked ? (
              <>
                <p className="small">
                  <strong>{sel.accepted}</strong> aceptados ({formatDuration(sel.acceptedSeconds)}) · {sel.pending} pendientes · {sel.rejected} rechazados
                  {sel.acceptedNeedingReview > 0 && <span className="warn-text"> · {sel.acceptedNeedingReview} aceptados con baja confianza</span>}
                </p>
                <label className="check" title="Reproduce el montaje saltando los tramos aceptados, como quedaría tras aplicarlos">
                  <input type="checkbox" checked={previewCuts} onChange={(e) => setPreviewCuts(e.target.checked)} disabled={ranges.length === 0} />
                  Previsualizar sin los cortes aceptados (barra espaciadora)
                </label>
                <div className="row">
                  <button className="primary" onClick={() => void apply()} disabled={busy || sel.accepted === 0}>
                    Aplicar {sel.accepted} cambios
                  </button>
                  <button onClick={() => void review()} disabled={busy || sel.accepted === 0} title="Exporta cómo quedaría, sin tocar el proyecto">
                    Renderizar revisión
                  </button>
                </div>
              </>
            ) : (
              <p className="small">
                Este plan ya está aplicado ({plan.status_counts.applied ?? 0} cambios). Para revisarlo de nuevo, deshaz la aplicación con Ctrl+Z.
              </p>
            )}
          </div>
        </>
      )}
      {!plan && plans.data && plans.data.plans.length === 0 && (
        <p className="muted small">Aún no hay ningún análisis. Elige un medio y pulsa «Analizar la voz».</p>
      )}
    </section>
  )
}
