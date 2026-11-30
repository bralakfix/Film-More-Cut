// Momentos destacados en «Medio original» (etapa 3 del plan A–H): configuración (cuántos, duración, tramos, modelo),
// progreso de SU tarea (la ventana de Tareas de la etapa 1 se abre sola), resultados editables sin regenerar, orden
// manual con ↑/↓, previsualización de inicio a fin y guardado como secciones o envío a la línea de tiempo.
// Habla solo con la API de la etapa 2; no la cambia.
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, Play, X } from 'lucide-react'
import { api, del, patch, post, put } from '../../api/client'
import type { MediaItem, MediaSection } from '../../api/types'
import { useProject } from '../../state/project'
import { statusLine } from '../jobs/jobInfo'
import {
  FALLBACK_SETTINGS, checkRanges, chronologicalIds, clock, displayName, flicksOf, isRunning, isSaved, jobForMedia,
  keepSelection, lengthError, lengthOf, moveId, needsReload, parseClock, pickSearch, rangesText, searchLabel, secondsOf, secondsText,
  selectedInOrder, toUiError, topError, waveMarks, type HighlightItem, type HighlightSearch, type HighlightSettings,
  type Range, type WaveMark,
} from './highlights'

interface Props {
  item: MediaItem
  seek: (s: number) => void
  playRange: (from: number, to: number) => void
  onMarks: (marks: WaveMark[]) => void
  /** Entrada y salida del panel (segundos) y cómo fijarlas («Ajustar» un momento a mano). */
  markIn: number | null
  markOut: number | null
  setMarks: (a: number | null, b: number | null) => void
  /** Secciones marcadas en el panel (se pueden usar como tramos de análisis). */
  pickedSections: MediaSection[]
}

/** Memorizado: `SourcePanel` se redibuja en cada fotograma (el tiempo de reproducción) y este panel no lo usa. */
export const HighlightsPanel = memo(HighlightsPanelView)

function HighlightsPanelView({ item, seek, playRange, onMarks, markIn, markOut, setMarks, pickedSections }: Props) {
  const { jobs, cancelJob, retryJob, setError, project } = useProject()
  const [settings, setSettings] = useState<HighlightSettings | null>(null)
  const [searches, setSearches] = useState<HighlightSearch[] | null>(null)
  const [chosenId, setChosenId] = useState<string | null>(null)
  const [top, setTop] = useState('10')
  const [length, setLength] = useState('')
  const [useLlm, setUseLlm] = useState(false)
  const [llmReady, setLlmReady] = useState(false)
  const [onlyRanges, setOnlyRanges] = useState(false)
  const [ranges, setRanges] = useState<Range[]>([])
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [busy, setBusy] = useState<Set<string>>(new Set())
  const [errors, setErrors] = useState<Map<string, string>>(new Map())
  const [adjusting, setAdjusting] = useState<string | null>(null)
  const [allLength, setAllLength] = useState('')
  const loadSeq = useRef(0) // una recarga antigua no pisa una respuesta más nueva
  const duration = item.duration ?? 0
  const limits = settings ?? FALLBACK_SETTINGS

  const job = jobForMedia(jobs, item.id)
  const running = isRunning(job)
  const current = useMemo(() => (searches ? pickSearch(searches, chosenId) : null), [searches, chosenId])
  const items = useMemo(() => current?.highlights ?? [], [current])
  const sectionIds = useMemo(() => new Set((item.sections ?? []).map((s) => s.id)), [item.sections])

  // ---- Carga ------------------------------------------------------------------------------------------------------
  const reload = useCallback(async () => {
    const seq = ++loadSeq.current
    try {
      const r = await api<{ searches: HighlightSearch[] }>(`/api/highlights?media_id=${item.id}`)
      if (seq === loadSeq.current) setSearches(r.searches)
    } catch (e) {
      if (seq === loadSeq.current) {
        setSearches([])
        setError(toUiError(e).message)
      }
    }
  }, [item.id, setError])

  useEffect(() => {
    let alive = true
    api<HighlightSettings>('/api/highlights/settings')
      .then((s) => {
        if (!alive) return
        setSettings(s)
        setLength((l) => l || String(s.default_length_s))
        setAllLength((l) => l || String(s.default_length_s))
      })
      .catch(() => alive && setSettings(FALLBACK_SETTINGS))
    api<{ llm: { ready: boolean } }>('/api/models').then((m) => alive && setLlmReady(m.llm.ready)).catch(() => undefined)
    return () => {
      alive = false
    }
  }, [])

  // Al cambiar de medio, todo vuelve a empezar; al terminar SU tarea, se abre la búsqueda que creó.
  useEffect(() => {
    setChosenId(null)
    setSelected(new Set())
    setErrors(new Map())
    setAdjusting(null)
    setRanges([])
    setOnlyRanges(false)
    void reload()
  }, [reload])
  const finishedId = job?.status === 'done' ? job.id : null
  useEffect(() => {
    if (!finishedId) return
    const hid = (job?.result as { highlights_id?: string } | null)?.highlights_id
    if (hid) setChosenId(hid)
    void reload()
  }, [finishedId]) // solo cuando termina OTRA tarea (no en cada evento de progreso)
  useEffect(() => {
    void reload() // el proyecto cambió (p. ej. se deshizo un guardado): la marca «guardado» depende de sus secciones
  }, [project?.version, reload])

  // La selección se queda con los ids que siguen existiendo.
  useEffect(() => setSelected((s) => keepSelection(s, items)), [items])

  // Marcas de la forma de onda: tramos (los que se configuran o los de la búsqueda) y momentos.
  const marks = useMemo(
    () => waveMarks(current, selected, onlyRanges ? ranges : [], duration),
    [current, selected, onlyRanges, ranges, duration],
  )
  useEffect(() => onMarks(marks), [marks, onMarks])
  useEffect(() => () => onMarks([]), [onMarks])

  // ---- Ayudas ------------------------------------------------------------------------------------------------------
  const setBusyKey = (key: string, on: boolean) =>
    setBusy((b) => {
      const next = new Set(b)
      if (on) next.add(key)
      else next.delete(key)
      return next
    })
  const setErr = (key: string, message: string | null) =>
    setErrors((m) => {
      const next = new Map(m)
      if (message) next.set(key, message)
      else next.delete(key)
      return next
    })
  /** Ejecuta una petición con su botón ocupado y su error junto al elemento (o en la barra general si es inesperado). */
  const run = async <T,>(key: string, fn: () => Promise<T>): Promise<T | null> => {
    if (busy.has(key)) return null
    setBusyKey(key, true)
    setErr(key, null)
    // Guardar y enviar comparten los mismos momentos: un aviso viejo de uno no debe quedarse junto al otro.
    if (key === 'save') setErr('send', null)
    if (key === 'send') setErr('save', null)
    try {
      return await fn()
    } catch (e) {
      const err = toUiError(e)
      if (err.local) setErr(key, err.message)
      else setError(err.message)
      if (needsReload(err.code)) void reload()
      return null
    } finally {
      setBusyKey(key, false)
    }
  }
  /** Sustituye la búsqueda por la que devuelve el servicio (sin recargar; no la pisa una recarga anterior). */
  const replace = (s: HighlightSearch) => {
    loadSeq.current++
    setSearches((list) => (list ? list.map((x) => (x.id === s.id ? s : x)) : [s]))
  }

  // ---- Configuración --------------------------------------------------------------------------------------------
  const topN = Number(top)
  const lengthS = Number(length.replace(',', '.'))
  const rangeCheck = checkRanges(onlyRanges ? ranges : [], duration, limits)
  const configErrors = [
    topError(topN, limits),
    lengthError(lengthS, limits),
    onlyRanges && ranges.length === 0 ? 'Añade al menos un tramo o analiza todo el medio.' : null,
    rangeCheck.errors.size ? 'Corrige los tramos marcados.' : null,
    rangeCheck.global,
  ].filter((x): x is string => !!x)

  const addRange = (r: Range) => setRanges((rs) => [...rs, r])
  const canAddFromMarks = markIn !== null && markOut !== null && markOut > markIn

  const startSearch = () =>
    run('search', async () => {
      const body = {
        media_id: item.id, top: topN, length_s: lengthS, use_llm: useLlm && llmReady,
        ...(onlyRanges ? { ranges: ranges.map((r) => ({ start: Math.round(r.start), end: Math.round(r.end) })) } : {}),
      }
      await post('/api/highlights', body)
    })

  // ---- Edición ----------------------------------------------------------------------------------------------------
  const ids = items.map((h) => h.id)
  const manual = !!current && ids.join() !== chronologicalIds(items).join()
  /** Devuelve true si el servicio lo aceptó (null si lo rechazó: el motivo ya se ve junto a la fila). */
  const editItem = (h: HighlightItem, body: Record<string, unknown>, key = `item:${h.id}`) =>
    run(key, async () => {
      replace(await patch<HighlightSearch>(`/api/highlights/${current!.id}/items/${h.id}`, body))
      return true
    })
  const removeItem = (h: HighlightItem, position: number) => {
    if (!window.confirm(`¿Quitar «${displayName(h, position)}» de esta búsqueda? No se puede deshacer.`)) return
    void run(`item:${h.id}`, async () => {
      replace(await del<HighlightSearch>(`/api/highlights/${current!.id}/items/${h.id}`))
    })
  }
  const reorder = (order: string[]) =>
    run('order', async () => {
      replace(await patch<HighlightSearch>(`/api/highlights/${current!.id}`, { order }))
    })
  const relengthAll = () => {
    const seconds = Number(allLength.replace(',', '.'))
    const err = lengthError(seconds, limits)
    if (err) return setErr('all-length', err)
    if (!window.confirm(`¿Cambiar todos los momentos a ${secondsText(seconds)}? Los que ya no quepan sin pisar a otro se quitarán de la búsqueda (no se puede deshacer).`)) return
    void run('all-length', async () => {
      replace(await patch<HighlightSearch>(`/api/highlights/${current!.id}`, { length_s: seconds }))
    })
  }

  // ---- Guardar y enviar ---------------------------------------------------------------------------------------------
  const saveSections = (chosen: string[]) =>
    run('save', async () => {
      await post(`/api/highlights/${current!.id}/save`, { ids: chosen })
      await reload()
    })
  /** Guarda los que falten como secciones y añade todas (en el orden mostrado) a la línea de tiempo. Con la API actual
   *  son DOS operaciones del proyecto: guardar y añadir (se deshacen por separado). */
  const sendToTimeline = (chosen: string[]) =>
    run('send', async () => {
      const byId = new Map(items.map((h) => [h.id, h]))
      const missing = chosen.filter((id) => !isSaved(byId.get(id)!, sectionIds))
      const fresh = new Map<string, string>()
      if (missing.length) {
        const res = await post<{ info: { section_ids: string[] } }>(`/api/highlights/${current!.id}/save`, { ids: missing })
        missing.forEach((id, i) => fresh.set(id, res.info.section_ids[i]))
      }
      const sectionList = chosen.map((id) => fresh.get(id) ?? byId.get(id)!.section_id!).filter(Boolean)
      await post(`/api/media/${item.id}/sections/to-timeline`, { section_ids: sectionList, gap_s: 0 })
      await reload()
    })

  // ---- Vista --------------------------------------------------------------------------------------------------------
  if (!searches || !settings) return <p className="muted small">Cargando los momentos destacados…</p>
  const chosen = selectedInOrder(items, selected)
  const allSelected = items.length > 0 && chosen.length === items.length

  return (
    <div className="highlights-panel" data-testid="highlights-panel">
      <p className="muted small">
        La IA busca los tramos más intensos por el volumen y el ritmo de la voz y por lo que se dice (necesita los subtítulos para valorar el contenido). No ve la imagen.
      </p>

      {running && job ? (
        <div className="track-card small" data-testid="highlights-job">
          <div className="row">
            <progress max={1} value={job.progress} />
            <span>{Math.round(job.progress * 100)} %</span>
            <button className="link" onClick={() => void cancelJob(job.id).catch(() => undefined)}>
              Cancelar
            </button>
          </div>
          <div className="muted">{statusLine(job, jobs)}</div>
        </div>
      ) : (
        <div className="hl-config small" data-testid="highlights-config">
          <div className="row wrap">
            <label>
              Cuántos
              <input type="number" min={1} max={limits.max_top} step={1} value={top} onChange={(e) => setTop(e.target.value)}
                aria-label="Cuántos momentos" className="hl-num" onKeyDown={(e) => e.stopPropagation()} />
            </label>
            <label>
              Duración de cada uno (s)
              <input type="number" min={limits.min_length_s} max={limits.max_length_s} step={1} value={length}
                onChange={(e) => setLength(e.target.value)} aria-label="Duración de cada momento en segundos" className="hl-num"
                onKeyDown={(e) => e.stopPropagation()} />
            </label>
            <button
              className="link" disabled={!!lengthError(lengthS, limits) || busy.has('default') || lengthS === settings.default_length_s}
              title="Usar esta duración por defecto en las próximas búsquedas"
              onClick={() => void run('default', async () => setSettings(await put<HighlightSettings>('/api/highlights/settings', { default_length_s: lengthS })))}
            >
              Usar como predeterminada ({secondsText(settings.default_length_s)})
            </button>
            {llmReady && (
              <label className="check">
                <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} aria-label="Valorar con el modelo de lenguaje" /> Valorar con el modelo de lenguaje (más lento)
              </label>
            )}
          </div>
          {errors.get('default') && <div className="bad-text">{errors.get('default')}</div>}

          <div className="row wrap">
            <label className="check">
              <input type="radio" name={`hl-scope-${item.id}`} checked={!onlyRanges} onChange={() => setOnlyRanges(false)} aria-label="Analizar todo el medio" /> Analizar todo el medio
            </label>
            <label className="check">
              <input type="radio" name={`hl-scope-${item.id}`} checked={onlyRanges} onChange={() => setOnlyRanges(true)} aria-label="Solo estos tramos" /> Solo estos tramos
            </label>
          </div>
          {onlyRanges && (
            <div className="hl-ranges">
              {ranges.length === 0 && <p className="muted">Añade tramos con la entrada y la salida (I/O) o con las secciones marcadas.</p>}
              <ul className="section-list">
                {ranges.map((r, i) => (
                  <RangeRow
                    key={`${i}-${r.start}-${r.end}`} index={i} range={r} error={rangeCheck.errors.get(i) ?? null}
                    onChange={(next) => setRanges((rs) => rs.map((x, k) => (k === i ? next : x)))}
                    onRemove={() => setRanges((rs) => rs.filter((_x, k) => k !== i))}
                    onGo={() => seek(secondsOf(r.start))}
                  />
                ))}
              </ul>
              <div className="row wrap">
                <button disabled={!canAddFromMarks} title={canAddFromMarks ? '' : 'Marca antes una entrada (I) y una salida (O)'}
                  onClick={() => addRange({ start: flicksOf(markIn!), end: flicksOf(markOut!) })}>
                  Añadir tramo con la entrada y la salida
                </button>
                <button disabled={pickedSections.length === 0} title={pickedSections.length ? '' : 'Marca secciones en la lista de arriba'}
                  onClick={() => setRanges((rs) => [...rs, ...pickedSections.map((s) => ({ start: s.start, end: s.end }))])}>
                  Usar las secciones marcadas ({pickedSections.length})
                </button>
              </div>
              {rangeCheck.joined > 0 && <p className="muted">{rangeCheck.joined === 1 ? 'Un par de tramos contiguos se unirá' : `${rangeCheck.joined} pares de tramos contiguos se unirán`} en uno.</p>}
              {rangeCheck.global && <p className="bad-text">{rangeCheck.global}</p>}
            </div>
          )}
          <div className="row wrap">
            <button className="primary" disabled={configErrors.length > 0 || busy.has('search')} title={configErrors.join(' ')} onClick={() => void startSearch()}>
              Buscar momentos destacados
            </button>
            {configErrors.length > 0 && <span className="bad-text">{configErrors[0]}</span>}
          </div>
          {errors.get('search') && <div className="bad-text">{errors.get('search')}</div>}
          {job && (job.status === 'failed' || job.status === 'cancelled') && (
            <div className="row wrap">
              <span className={job.status === 'failed' ? 'bad-text' : 'muted'}>
                {job.status === 'failed' ? `La última búsqueda falló: ${job.error?.user_message ?? 'error desconocido'}` : 'La última búsqueda se canceló.'}
              </span>
              {job.retryable && !job.retried_by && (
                <button className="link" onClick={() => void retryJob(job.id).catch(() => undefined)}>
                  Reintentar
                </button>
              )}
            </div>
          )}
        </div>
      )}

      {current && (
        <div className="track-card" data-testid="highlights">
          <div className="row wrap small">
            <strong>{items.length} momentos</strong>
            <span className="muted">
              {secondsText(current.seconds)}{current.with_transcript ? '' : ' · solo audio'}
              {current.length_s ? ` · ${secondsText(current.length_s)} cada uno` : ''}
              {rangesText(current, duration)}
            </span>
            <span className="spacer" />
            {searches.length > 1 && (
              <select value={current.id} onChange={(e) => setChosenId(e.target.value)} aria-label="Búsqueda que se muestra">
                {searches.map((s) => (
                  <option key={s.id} value={s.id}>
                    {searchLabel(s)}
                  </option>
                ))}
              </select>
            )}
            <button className="icon" aria-label="Borrar esta búsqueda" title="Borrar esta búsqueda (las secciones guardadas se quedan)"
              onClick={() => {
                if (!window.confirm('¿Borrar esta búsqueda? Las secciones que ya guardaste se quedan.')) return
                void run('delete-search', async () => {
                  await del(`/api/highlights/${current.id}`)
                  setChosenId(null)
                  await reload()
                })
              }}>
              <X size={14} aria-hidden />
            </button>
          </div>
          {current.notes.map((n) => (
            <p key={n} className="muted small">
              {n}
            </p>
          ))}

          {items.length > 0 && (
            <>
              <div className="row wrap small hl-bulk">
                <label className="check">
                  <input type="checkbox" checked={allSelected} onChange={(e) => setSelected(e.target.checked ? new Set(ids) : new Set())} aria-label="Marcar todos" />
                  {chosen.length ? `${chosen.length} marcados` : 'Marcar todos'}
                </label>
                <button disabled={!chosen.length || busy.has('save')} onClick={() => void saveSections(chosen)}>Guardar marcados como secciones</button>
                <button disabled={busy.has('save')} onClick={() => void saveSections(ids)}>Guardar todos</button>
                <button disabled={!chosen.length || busy.has('send')} onClick={() => void sendToTimeline(chosen)}
                  title="Guarda los que falten como secciones y los añade al final de la línea de tiempo, en este orden (dos pasos en el historial)">
                  Enviar marcados a la línea de tiempo
                </button>
              </div>
              {(['save', 'send'] as const).map((k) => errors.get(k) && <div key={k} className="bad-text small">{errors.get(k)}</div>)}
              <div className="row wrap small hl-bulk">
                <span className="muted">Orden: {manual ? 'manual' : 'cronológico'}</span>
                {manual && <button className="link" disabled={busy.has('order')} onClick={() => void reorder(chronologicalIds(items))}>Volver a cronológico</button>}
                <span className="spacer" />
                <label>
                  Duración de todos (s)
                  <input type="number" className="hl-num" min={limits.min_length_s} max={limits.max_length_s} value={allLength}
                    onChange={(e) => setAllLength(e.target.value)} aria-label="Nueva duración para todos los momentos" onKeyDown={(e) => e.stopPropagation()} />
                </label>
                <button disabled={busy.has('all-length')} onClick={relengthAll}>Aplicar a todos</button>
              </div>
              {(['order', 'all-length'] as const).map((k) => errors.get(k) && <div key={k} className="bad-text small">{errors.get(k)}</div>)}
            </>
          )}

          <ol className="highlight-list">
            {items.map((h, i) => (
              <MomentRow
                key={h.id} h={h} position={i} last={i === items.length - 1} picked={selected.has(h.id)}
                saved={isSaved(h, sectionIds)} busy={busy.has(`item:${h.id}`) || busy.has('order')} error={errors.get(`item:${h.id}`) ?? null}
                adjusting={adjusting === h.id} limits={limits} marksReady={canAddFromMarks}
                onPick={(on) => setSelected((s) => { const n = new Set(s); if (on) n.add(h.id); else n.delete(h.id); return n })}
                onGo={() => seek(secondsOf(h.start))}
                onPreview={() => playRange(secondsOf(h.start), secondsOf(h.end))}
                onMove={(dir) => void reorder(moveId(ids, h.id, dir))}
                onRename={(name) => void editItem(h, { name })}
                onLength={(s) => void editItem(h, { length_s: s })}
                onAdjust={() => {
                  setAdjusting(h.id)
                  setMarks(secondsOf(h.start), secondsOf(h.end))
                  seek(secondsOf(h.start))
                }}
                onSaveMarks={() => {
                  // Solo se sale del ajuste si se guardó; si se rechazó, se sigue ajustando con el motivo a la vista.
                  void editItem(h, { start: flicksOf(markIn!), end: flicksOf(markOut!) }).then((ok) => ok && setAdjusting(null))
                }}
                onCancelAdjust={() => setAdjusting(null)}
                onRemove={() => removeItem(h, i)}
              />
            ))}
          </ol>
        </div>
      )}
    </div>
  )
}

function RangeRow(props: { index: number; range: Range; error: string | null; onChange: (r: Range) => void; onRemove: () => void; onGo: () => void }) {
  const { range } = props
  const [a, setA] = useState(clock(secondsOf(range.start)))
  const [b, setB] = useState(clock(secondsOf(range.end)))
  const commit = (which: 'start' | 'end', text: string) => {
    const s = parseClock(text)
    if (s === null) {
      if (which === 'start') setA(clock(secondsOf(range.start)))
      else setB(clock(secondsOf(range.end)))
      return
    }
    props.onChange({ ...range, [which]: flicksOf(s) })
  }
  return (
    <li className={`small section-row${props.error ? ' hl-invalid' : ''}`}>
      <span className="muted">Tramo {props.index + 1}</span>
      <input value={a} onChange={(e) => setA(e.target.value)} onBlur={() => commit('start', a)} aria-label={`Inicio del tramo ${props.index + 1}`}
        className="hl-time" onKeyDown={(e) => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); e.stopPropagation() }} />
      –
      <input value={b} onChange={(e) => setB(e.target.value)} onBlur={() => commit('end', b)} aria-label={`Fin del tramo ${props.index + 1}`}
        className="hl-time" onKeyDown={(e) => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); e.stopPropagation() }} />
      <span className="muted">{secondsText(Math.max(0, secondsOf(range.end - range.start)))}</span>
      <button className="link" onClick={props.onGo}>Ir</button>
      <button className="icon" aria-label={`Quitar el tramo ${props.index + 1}`} onClick={props.onRemove}>
        <X size={14} aria-hidden />
      </button>
      {props.error && <span className="bad-text">{props.error}</span>}
    </li>
  )
}

function MomentRow(props: {
  h: HighlightItem
  position: number
  last: boolean
  picked: boolean
  saved: boolean
  busy: boolean
  error: string | null
  adjusting: boolean
  limits: HighlightSettings
  marksReady: boolean
  onPick: (on: boolean) => void
  onGo: () => void
  onPreview: () => void
  onMove: (dir: -1 | 1) => void
  onRename: (name: string) => void
  onLength: (seconds: number) => void
  onAdjust: () => void
  onSaveMarks: () => void
  onCancelAdjust: () => void
  onRemove: () => void
}) {
  const { h, position } = props
  const label = displayName(h, position)
  const [name, setName] = useState(h.name ?? '')
  const [len, setLen] = useState(String(h.length_s))
  useEffect(() => setName(h.name ?? ''), [h.name])
  useEffect(() => setLen(String(h.length_s)), [h.length_s])
  const lenErr = lengthError(Number(len.replace(',', '.')), props.limits)
  return (
    <li className={`small hl-moment${props.picked ? ' picked' : ''}`} data-testid="highlight-row">
      <div className="row wrap">
        <input type="checkbox" checked={props.picked} onChange={(e) => props.onPick(e.target.checked)} aria-label={`Marcar ${label}`} />
        <input value={name} placeholder={label} maxLength={80} aria-label={`Nombre de ${label}`} className="hl-name" disabled={props.busy}
          onChange={(e) => setName(e.target.value)}
          onBlur={() => name.trim() !== (h.name ?? '') && props.onRename(name.trim())}
          onKeyDown={(e) => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); e.stopPropagation() }} />
        <button className="link" onClick={props.onGo} title="Ir a este momento">
          {clock(secondsOf(h.start))}–{clock(secondsOf(h.end))}
        </button>
        <span className="muted">{secondsText(lengthOf(h))} · puntuación {h.score.toFixed(2)}</span>
        {props.saved && <span className="chip info">guardado</span>}
        <span className="spacer" />
        <button className="icon" onClick={props.onPreview} aria-label={`Previsualizar ${label}`} title="Reproducir de inicio a fin">
          <Play size={14} aria-hidden />
        </button>
        <button className="icon" disabled={position === 0 || props.busy} onClick={() => props.onMove(-1)} aria-label={`Subir ${label}`} title="Subir">
          <ArrowUp size={14} aria-hidden />
        </button>
        <button className="icon" disabled={props.last || props.busy} onClick={() => props.onMove(1)} aria-label={`Bajar ${label}`} title="Bajar">
          <ArrowDown size={14} aria-hidden />
        </button>
        <button className="icon" disabled={props.busy} onClick={props.onRemove} aria-label={`Quitar ${label}`} title="Quitar de la búsqueda">
          <X size={14} aria-hidden />
        </button>
      </div>
      <div className="row wrap">
        <label>
          Duración (s)
          <input type="number" className="hl-num" min={props.limits.min_length_s} max={props.limits.max_length_s} value={len} disabled={props.busy}
            onChange={(e) => setLen(e.target.value)} aria-label={`Duración de ${label} en segundos`} onKeyDown={(e) => e.stopPropagation()} />
        </label>
        <button disabled={props.busy || !!lenErr || Number(len.replace(',', '.')) === h.length_s} title={lenErr ?? 'Recalcula este momento alrededor de su centro; los demás no cambian'}
          onClick={() => props.onLength(Number(len.replace(',', '.')))}>
          Aplicar
        </button>
        {props.adjusting ? (
          <>
            <button disabled={props.busy || !props.marksReady} onClick={props.onSaveMarks} title="Usa la entrada (I) y la salida (O) actuales">
              Guardar inicio y fin
            </button>
            <button className="link" onClick={props.onCancelAdjust}>Cancelar ajuste</button>
          </>
        ) : (
          <button onClick={props.onAdjust} title="Carga su inicio y fin en la entrada y la salida (I/O) para moverlos a mano">
            Ajustar a mano
          </button>
        )}
      </div>
      <div className="muted">{h.reasons.join(' · ')}</div>
      {(h.adjust ?? []).map((n) => (
        <div key={n} className="muted hl-adjust">{n}</div>
      ))}
      {h.text && <div className="clip-text">«{h.text.slice(0, 140)}{h.text.length > 140 ? '…' : ''}»</div>}
      {props.error && <div className="bad-text">{props.error}</div>}
    </li>
  )
}
