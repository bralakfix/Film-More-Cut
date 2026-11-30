import { useEffect, useMemo, useState } from 'react'
import { Check, Play, X } from 'lucide-react'
import { api, post } from '../../api/client'
import type { Clip, PluginInfo } from '../../api/types'
import { pluginStore } from '../../render/pluginStore'
import { FLICKS_PER_SECOND as F, formatTimecode } from '../../shared/timebase'
import { useProject } from '../../state/project'
import { useEditor, usePlayerSnapshot } from '../editor/EditorContext'
import { snapFrame } from '../timeline/math'
import { SchemaForm } from '../plugins/SchemaForm'
import { KIND_LABEL, ORIGIN_LABEL, nodeTitle, sceneOf, templateValues, textNodes } from './helpers'

interface Suggestion {
  id: string
  kind: string
  template: string
  params: Record<string, unknown>
  start: number
  duration: number
  source_text: string
  reason: string
  confidence: number
  status: 'proposed' | 'accepted' | 'rejected'
  llm: { keep: boolean; reason: string } | null
}

interface Suggestions {
  items: Suggestion[]
  notes?: string[]
  discarded_by_model?: number
  llm: { ready: boolean; model: string | null }
  has_captions: boolean
}

/** Hook: lista de plugins del editor (se vuelve a leer cuando llega). */
export function usePlugins(): PluginInfo[] {
  const [list, setList] = useState<PluginInfo[]>(pluginStore.list)
  useEffect(() => {
    setList(pluginStore.list)
    const off = pluginStore.subscribe(() => setList([...pluginStore.list]))
    void pluginStore.load()
    return off
  }, [])
  return list
}

/** Gráficos: plantillas para añadir, parámetros del gráfico seleccionado y propuestas de la IA según lo que se dice.
 *  `part`: «library» (plantillas e ideas, biblioteca de la izquierda), «selected» (el gráfico seleccionado, inspector). */
export function GraphicsPanel({ part = 'all' }: { part?: 'all' | 'library' | 'selected' | 'ideas' }) {
  const ed = useEditor()
  const { edit, jobs, setError } = useProject()
  const plugins = usePlugins()
  const time = usePlayerSnapshot(ed.player).time
  const templates = useMemo(() => plugins.filter((p) => p.type === 'graphics_template' && p.status === 'loaded'), [plugins])
  const clip = useMemo(() => {
    const id = [...ed.selection][0]
    return ed.selection.size === 1 ? ed.tracks.flatMap((t) => t.clips).find((c) => c.id === id && c.scene) ?? null : null
  }, [ed.selection, ed.tracks])

  const add = async (id: string) => {
    const start = snapFrame(time, ed.rate)
    const r = await edit({ op: 'graphic.add', template: { id }, start })
    if (r?.info.clip_id) ed.setSelection(new Set([r.info.clip_id]))
  }

  if (part === 'ideas') return <Suggestions jobs={jobs} setError={setError} />
  if (part === 'selected') {
    return (
      <section className="side-panel graphics">
        {clip ? <GraphicEditor clip={clip} plugins={plugins} /> : <p className="muted small">Selecciona un gráfico en la línea de tiempo.</p>}
      </section>
    )
  }
  return (
    <section className="side-panel graphics">
      <div className="panel-head">
        <h2>Gráficos</h2>
      </div>
      <h3>Añadir en el cabezal</h3>
      {templates.length === 0 ? (
        <p className="muted small">Cargando plantillas…</p>
      ) : (
        <div className="template-grid">
          {templates.map((p) => (
            <button key={p.id} className="template" title={p.description ?? ''} onClick={() => void add(p.id)}>
              {p.name}
            </button>
          ))}
        </div>
      )}
      <p className="muted small">
        Se colocan en una pista de gráficos (se crea si hace falta) y duran 5 s; recórtalos para cambiar la duración y su entrada y salida se
        ajustan solas.
      </p>
      {part === 'all' && clip && <GraphicEditor clip={clip} plugins={plugins} />}
      <Suggestions jobs={jobs} setError={setError} />
    </section>
  )
}

function GraphicEditor({ clip, plugins }: { clip: Clip; plugins: PluginInfo[] }) {
  const { edit } = useProject()
  const ed = useEditor()
  const locked = ed.tracks.some((t) => t.clips.some((c) => c.id === clip.id) && t.locked)
  const scene = sceneOf(clip)!
  const plugin = clip.template ? plugins.find((p) => p.id === clip.template!.id) : undefined
  return (
    <div className="graphic-editor">
      <h3>{clip.name ?? 'Gráfico'}</h3>
      <p className="muted small">
        <span className={`chip origin ${clip.origin ?? 'user'}`}>{ORIGIN_LABEL[clip.origin ?? 'user']}</span>
        {' · '}
        {formatTimecode(clip.timeline_start, ed.rate)} · {(clip.duration / F).toFixed(1).replace('.', ',')} s
      </p>
      {clip.template ? (
        <SchemaForm
          schema={plugin?.config_schema}
          values={templateValues(clip, plugin)}
          disabled={locked}
          onCommit={(patch) => void edit({ op: 'graphic.update', clip_id: clip.id, params: patch })}
        />
      ) : (
        <>
          <p className="muted small">Este gráfico se editó a mano: ya no depende de su plantilla. Cambia sus textos aquí.</p>
          {textNodes(scene).map((n) => (
            <TextRow key={n.id} id={n.id} label={nodeTitle(n)} value={n.text ?? ''} curve={n.curve ?? 0} disabled={locked} clipId={clip.id} />
          ))}
        </>
      )}
      {clip.template && (
        <details>
          <summary className="small">Editar elementos a mano</summary>
          <p className="muted small">Al cambiar un elemento, el gráfico deja de seguir su plantilla (los parámetros de arriba ya no lo rehacen).</p>
          {textNodes(scene).map((n) => (
            <TextRow key={n.id} id={n.id} label={nodeTitle(n)} value={n.text ?? ''} curve={n.curve ?? 0} disabled={locked} clipId={clip.id} />
          ))}
        </details>
      )}
    </div>
  )
}

function TextRow({
  clipId,
  id,
  label,
  value,
  curve = 0,
  disabled,
}: {
  clipId: string
  id: string
  label: string
  value: string
  curve?: number
  disabled: boolean
}) {
  const { edit } = useProject()
  const [draft, setDraft] = useState(value)
  const [curveDraft, setCurveDraft] = useState(curve)
  useEffect(() => setDraft(value), [value])
  useEffect(() => setCurveDraft(curve), [curve])
  const commit = () => draft !== value && void edit({ op: 'scene.node.update', clip_id: clipId, node_id: id, props: { text: draft } })
  const commitCurve = (next: number) =>
    next !== curve && void edit({ op: 'scene.node.update', clip_id: clipId, node_id: id, props: { curve: next === 0 ? null : next } })
  return (
    <div className="field text-field">
      <label className="field-label" title={id}>
        {label}
      </label>
      <input
        type="text"
        aria-label={label}
        value={draft}
        disabled={disabled}
        maxLength={400}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === 'Enter') commit()
          e.stopPropagation()
        }}
      />
      <div className="row small">
        <span className="muted small">Curvatura</span>
        <input
          type="range"
          aria-label={`Curvatura de ${label}`}
          min={-1}
          max={1}
          step={0.05}
          value={curveDraft}
          disabled={disabled}
          onChange={(e) => setCurveDraft(Number(e.target.value))}
          onMouseUp={() => commitCurve(curveDraft)}
          onTouchEnd={() => commitCurve(curveDraft)}
        />
        <span className="muted small">{Math.round(curveDraft * 100)}%</span>
      </div>
    </div>
  )
}

function Suggestions({ jobs, setError }: { jobs: ReturnType<typeof useProject>['jobs']; setError: (e: string | null) => void }) {
  const ed = useEditor()
  const [data, setData] = useState<Suggestions | null>(null)
  const [useLlm, setUseLlm] = useState(true)
  const [starting, setStarting] = useState(false)
  const running = jobs.find((j) => j.type === 'ai.graphics' && ['queued', 'running', 'cancelling'].includes(j.status))
  const lastDone = jobs.find((j) => j.type === 'ai.graphics' && j.status === 'done')
  const failed = jobs.find((j) => j.type === 'ai.graphics' && j.status === 'failed')
  const reload = () => api<Suggestions>('/api/ai/graphics').then(setData).catch(() => setData(null))
  useEffect(() => {
    void reload()
  }, [lastDone?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    setStarting(true)
    setError(null)
    try {
      await post('/api/ai/graphics/suggest', { use_llm: useLlm && !!data?.llm.ready })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setStarting(false)
    }
  }
  const accept = async (s: Suggestion) => {
    try {
      const r = await post<{ edit: { info: { clip_id?: string } } }>(`/api/ai/graphics/${s.id}/accept`, {})
      if (r.edit.info.clip_id) ed.setSelection(new Set([r.edit.info.clip_id]))
      ed.actions.seek(s.start)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
    void reload()
  }
  const reject = (s: Suggestion) => void post(`/api/ai/graphics/${s.id}/reject`, {}).then(reload)

  const pending = data?.items.filter((i) => i.status === 'proposed') ?? []
  const done = data?.items.filter((i) => i.status !== 'proposed') ?? []
  return (
    <div className="graphic-suggestions">
      <h3>Ideas de la IA</h3>
      <p className="muted small">
        La IA lee la transcripción y propone gráficos (cifras, pasos, comparaciones, presentaciones, definiciones). Tú decides: nada se añade sin tu
        aceptación, y lo aceptado queda marcado como «sugerido por la IA». Todo se hace en este equipo.
      </p>
      {data && !data.has_captions && <p className="banner small">Primero genera los subtítulos del video (pestaña Subtítulos): las ideas salen de lo que se dice.</p>}
      <label className="check" title={data?.llm.ready ? '' : 'Instala el modelo de lenguaje desde «Modelos de IA».'}>
        <input type="checkbox" checked={useLlm && !!data?.llm.ready} disabled={!data?.llm.ready} onChange={(e) => setUseLlm(e.target.checked)} />
        Redactar las etiquetas con el modelo de lenguaje local
      </label>
      {running ? (
        <div className="row small">
          <progress max={1} value={running.progress} />
          <span>{Math.round(running.progress * 100)} %</span>
          <span className="muted">{running.message}</span>
        </div>
      ) : (
        <button className="primary" disabled={starting || !data?.has_captions} onClick={() => void start()}>
          Buscar ideas para gráficos
        </button>
      )}
      {failed && !running && <div className="banner error small">{failed.error?.user_message}</div>}
      {data?.notes?.map((n) => (
        <p key={n} className="muted small">
          {n}
        </p>
      ))}
      {pending.length === 0 && data && data.items.length > 0 && <p className="muted small">No quedan propuestas pendientes.</p>}
      <ul className="suggestions">
        {pending.map((s) => (
          <li key={s.id}>
            <div className="row small">
              <strong>{KIND_LABEL[s.kind] ?? s.kind}</strong>
              <span className="muted">{formatTimecode(s.start, ed.rate)}</span>
              <span className="chip" title="Confianza del detector">
                {Math.round(s.confidence * 100)} %
              </span>
            </div>
            <p className="small quote">«{s.source_text}»</p>
            <p className="muted small">{s.reason}</p>
            <p className="small">
              {Object.entries(s.params)
                .filter(([, v]) => typeof v === 'string' && v)
                .map(([, v]) => String(v))
                .slice(0, 3)
                .join(' · ')}
            </p>
            <div className="row">
              <button className="btn-icon" onClick={() => ed.actions.seek(s.start)} title="Ir a ese momento">
                <Play size={14} aria-hidden />
                Ver
              </button>
              <button className="primary btn-icon" onClick={() => void accept(s)}>
                <Check size={14} aria-hidden />
                Aceptar
              </button>
              <button className="btn-icon" onClick={() => reject(s)}>
                <X size={14} aria-hidden />
                Rechazar
              </button>
            </div>
          </li>
        ))}
      </ul>
      {done.length > 0 && (
        <p className="muted small">
          {done.filter((i) => i.status === 'accepted').length} aceptadas · {done.filter((i) => i.status === 'rejected').length} rechazadas
          {data?.discarded_by_model ? ` · ${data.discarded_by_model} descartadas por el modelo` : ''}
        </p>
      )}
    </div>
  )
}
