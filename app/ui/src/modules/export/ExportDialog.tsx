import { X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { api, bridge, del, exportUrl, post } from '../../api/client'
import type { CaptionsOverview, ExportItem, ExportOptions, ExportProfile, ExportReport } from '../../api/types'
import { Chip } from '../../shared/Chip'
import { formatTimecode } from '../../shared/timebase'
import { useApi } from '../../shared/useApi'
import { useProject } from '../../state/project'
import { FPS_CHOICES, fpsLabel, sizeProblem } from '../home/aspect'
import { estimateText, parseTimecode, spanProblem, type RangeMode, type SizeEstimate, type Span } from './range'
import { controlsFor, summaryText } from './sections'

const QUALITY = { high: 'Alta', medium: 'Media', low: 'Baja (archivo pequeño)' } as const
const FOLDER_KEY = 'vedit.export.folder.v1'
// Intermedios: el navegador (y la ventana de Electron) no los decodifica; se reproducen en el programa de edición.
const BROWSER_CANT_PLAY = ['prores', 'dnxhd', 'cfhd']
const F = 705_600_000

function savedFolder(): string {
  try {
    return localStorage.getItem(FOLDER_KEY) ?? ''
  } catch {
    return ''
  }
}

function seconds(flicks: number): string {
  const s = flicks / F
  return s < 60 ? `${s.toFixed(2).replace('.', ',')} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`
}

function mb(bytes: number): string {
  if (bytes >= 2 ** 30) return `${(bytes / 2 ** 30).toFixed(2)} GB`
  if (bytes >= 2 ** 20) return `${(bytes / 2 ** 20).toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

function eta(seconds: number | null | undefined): string {
  if (seconds == null) return ''
  return seconds < 60 ? `quedan ${Math.ceil(seconds)} s` : `quedan ${Math.floor(seconds / 60)} min ${Math.ceil(seconds % 60)} s`
}

export function ExportDialog({ onClose, playhead, selectedSpan = null }: {
  onClose: () => void
  /** Cabezal del editor (flicks) y tramo de los clips seleccionados: para elegir qué parte se exporta. */
  playhead?: () => number
  selectedSpan?: Span | null
}) {
  const { project, jobs, cancelJob } = useProject()
  const doc = project?.document
  const rate = doc?.settings.fps ?? { num: 30, den: 1 }
  const total = useMemo(
    () => Math.max(0, ...(doc?.timeline.tracks ?? []).flatMap((t) => t.clips.map((c) => c.timeline_start + c.duration))),
    [doc],
  )
  const tc = (flicks: number) => formatTimecode(Math.max(0, flicks), rate)
  const [rangeMode, setRangeMode] = useState<RangeMode>('all')
  const [inText, setInText] = useState(() => tc(0))
  const [outText, setOutText] = useState(() => tc(total))
  const [sizeMode, setSizeMode] = useState<'profile' | 'project' | 'custom'>('profile')
  const [customW, setCustomW] = useState(1920)
  const [customH, setCustomH] = useState(1080)
  const [fpsChoice, setFpsChoice] = useState('')
  const [folder, setFolder] = useState(savedFolder)
  const [estimate, setEstimate] = useState<SizeEstimate | null>(null)
  const [estimateError, setEstimateError] = useState<string | null>(null)
  const [estimateJob, setEstimateJob] = useState<string | null>(null)
  const options = useApi<ExportOptions>('/api/export/options')
  const [profileId, setProfileId] = useState('youtube-1080p')
  const [encoder, setEncoder] = useState<string>('')
  const [quality, setQuality] = useState<string>('')
  const [fit, setFit] = useState<string>('')
  const [name, setName] = useState(project?.document.name ?? 'exportacion')
  const [limitBitrate, setLimitBitrate] = useState(false)
  const [bitrate, setBitrate] = useState(8000)
  const [jobId, setJobId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [past, setPast] = useState<ExportItem[]>([])
  const [playing, setPlaying] = useState<string | null>(null)
  const [subtitles, setSubtitles] = useState<'none' | 'burn' | 'track'>('none')
  const [sidecars, setSidecars] = useState<string[]>([])
  const [cueCount, setCueCount] = useState(0)
  const [loudness, setLoudness] = useState('')
  const [segments, setSegments] = useState('auto')
  const [container, setContainer] = useState('mp4')
  const [chapters, setChapters] = useState(false)
  const [extras, setExtras] = useState<string[]>([])
  const [batchIds, setBatchIds] = useState<string[]>([])
  const markerCount = project?.document.timeline.markers?.length ?? 0
  const [cache, setCache] = useState<{ files: number; bytes: number } | null>(null)
  // La matriz de formatos del servicio dice qué admite cada uno: códecs de vídeo (WebM solo VP9, el GIF el suyo, el
  // solo audio ninguno), pista de subtítulos y capítulos.
  const formatOf = (id: string) => options.data?.containers?.find((c) => c.id === id)
  const format = formatOf(container)
  const kind = format?.kind ?? 'video'
  const codecs = format?.codecs ?? []
  const controls = controlsFor(format, encoder)
  // Al cambiar a un formato que no admite el codificador elegido (ProRes en MP4), se toma el primero disponible de ese formato.
  useEffect(() => {
    if (codecs.length > 1 && !codecs.some((c) => c.id === encoder)) setEncoder(codecs.find((c) => c.available)?.id ?? codecs[0].id)
  }, [codecs, encoder])
  const [audioRate, setAudioRate] = useState('')
  const [audioChannels, setAudioChannels] = useState(2)
  const [audioKbps, setAudioKbps] = useState(192)
  const [alpha, setAlpha] = useState(false)
  const [profileName, setProfileName] = useState<string | null>(null)
  const [profileNote, setProfileNote] = useState<string | null>(null)

  // Cuántos subtítulos son visibles en el montaje (si no hay ninguno, no se ofrecen las opciones de subtítulos).
  useEffect(() => {
    api<CaptionsOverview>('/api/project/captions')
      .then((c) => setCueCount(c.cues.length))
      .catch(() => setCueCount(0))
  }, [])

  const profile: ExportProfile | undefined = options.data?.profiles.find((p) => p.id === profileId)
  const job = jobs.find((j) => j.id === jobId)
  const busy = job ? ['queued', 'running', 'cancelling'].includes(job.status) : false
  const report = job?.status === 'done' ? (job.result as unknown as ExportReport) : null

  // Al cambiar de perfil, lo que guarda el perfil vuelve a sus valores: formato, codificador, calidad, encuadre, tasa de
  // bits y sonoridad (los perfiles del usuario pueden ser de cualquier formato).
  useEffect(() => {
    if (!profile || !options.data) return
    const preferred = options.data.encoders.find((e) => e.id === profile.encoder && e.available)
    setEncoder(preferred ? preferred.id : (options.data.encoders.find((e) => e.available)?.id ?? profile.encoder))
    setQuality(profile.quality)
    setFit(profile.fit)
    setContainer(profile.container ?? 'mp4')
    setLimitBitrate(!!profile.bitrate_kbps)
    if (profile.bitrate_kbps) setBitrate(profile.bitrate_kbps)
    setLoudness(profile.loudness_lufs != null ? String(profile.loudness_lufs) : '')
    setSizeMode('profile')
    setFpsChoice('')
    setAudioRate(profile.audio_rate ? String(profile.audio_rate) : '')
    setAudioChannels(profile.audio_channels ?? 2)
    setAudioKbps(profile.audio_bitrate_kbps ?? 192)
    setAlpha(!!profile.alpha)
  }, [profile, options.data])

  const loadPast = () => {
    api<{ exports: ExportItem[] }>('/api/project/exports').then((r) => setPast(r.exports)).catch(() => setPast([]))
  }
  useEffect(loadPast, [job?.status])
  const loadCache = () => {
    api<{ files: number; bytes: number }>('/api/exports/cache').then(setCache).catch(() => setCache(null))
  }
  useEffect(loadCache, [job?.status])

  // Qué parte del montaje, a qué tamaño y fps, y dónde.
  let span: Span | null = null
  if (rangeMode === 'selection') span = selectedSpan
  else if (rangeMode === 'range') {
    const a = parseTimecode(inText, rate)
    const b = parseTimecode(outText, rate)
    span = a == null || b == null ? null : { start: a, end: b }
  }
  const rangeError =
    rangeMode === 'all' ? null : rangeMode === 'selection' && !selectedSpan ? 'No hay clips seleccionados en la línea de tiempo.' : spanProblem(span, total)
  const size =
    sizeMode === 'custom' ? { width: customW, height: customH }
      : sizeMode === 'project' && doc ? { width: doc.settings.width, height: doc.settings.height }
        : null // fmt: skip
  const sizeError = size && kind !== 'audio' ? sizeProblem(size.width, size.height) : null
  const fps = fpsChoice ? FPS_CHOICES[Number(fpsChoice)] : null
  const chooseFolder = (value: string) => {
    setFolder(value)
    try {
      if (value.trim()) localStorage.setItem(FOLDER_KEY, value.trim())
      else localStorage.removeItem(FOLDER_KEY)
    } catch {
      /* sin almacenamiento: la carpeta vale para esta ventana */
    }
  }

  // Lo que pide la exportación en un formato: lo que no admite ese formato se omite (como oculta el formulario).
  const bodyFor = (id: string) => {
    const f = formatOf(id)
    const k = f?.kind ?? 'video'
    const c = controlsFor(f, encoder)
    return {
      profile_id: profileId,
      width: k !== 'audio' && size ? size.width : null,
      height: k !== 'audio' && size ? size.height : null,
      fps: k !== 'audio' && fps ? { num: fps.num, den: fps.den } : null,
      range: span,
      folder: folder.trim() || null,
      // Solo si ese formato deja elegir y admite el codificador elegido; si no, el servicio usa el del formato.
      encoder: (f?.codecs.length ?? 0) > 1 && f?.codecs.some((c) => c.id === encoder) ? encoder : null,
      quality,
      fit,
      name,
      bitrate_kbps: limitBitrate && c.bitrate ? bitrate : null,
      audio_rate: c.audio && audioRate && (audioRate !== '44100' || c.rate44) ? Number(audioRate) : null,
      audio_channels: c.audio ? audioChannels : null,
      audio_bitrate_kbps: c.audioBitrate ? audioKbps : null,
      alpha: c.alpha && alpha ? true : null,
      subtitles: cueCount > 0 && k !== 'audio' && (subtitles !== 'track' || f?.subtitle_track) ? subtitles : 'none',
      sidecars: cueCount > 0 ? sidecars : [],
      loudness_lufs: loudness && k !== 'gif' ? Number(loudness) : null,
      segments: id === 'mp4' ? segments : 'off',
      container: id,
      chapters: chapters && !!f?.chapters,
    }
  }

  // Tamaño estimado: por cuenta en cuanto cambian los ajustes; si depende de la imagen, al pulsar «Calcular» se miden
  // unas muestras en un trabajo (que se puede seguir en Tareas).
  const estimateBody = profile && encoder && !rangeError && !sizeError ? JSON.stringify({ ...bodyFor(container), name: undefined }) : null
  useEffect(() => {
    setEstimate(null)
    setEstimateError(null)
    setEstimateJob(null)
    if (!estimateBody) return
    let live = true
    const timer = setTimeout(() => {
      post<SizeEstimate>('/api/project/export/estimate', JSON.parse(estimateBody))
        .then((r) => live && setEstimate(r))
        .catch((e) => live && setEstimateError(e instanceof Error ? e.message : String(e)))
    }, 400)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [estimateBody])
  const measuring = jobs.find((j) => j.id === estimateJob)
  const measured = measuring?.status === 'done' ? (measuring.result as unknown as SizeEstimate) : null
  const measure = async () => {
    if (!estimateBody) return
    try {
      const r = await post<{ job: { id: string } }>('/api/project/export/estimate', { ...JSON.parse(estimateBody), samples: true })
      setEstimateJob(r.job.id)
    } catch (e) {
      setEstimateError(e instanceof Error ? e.message : String(e))
    }
  }

  const summary = summaryText({
    format,
    encoder,
    width: size?.width ?? profile?.width ?? 0,
    height: size?.height ?? profile?.height ?? 0,
    fps: fps ? `${fps.label} fps` : fpsLabel(profile?.fps ?? rate),
    quality,
    bitrateKbps: limitBitrate ? bitrate : null,
    alpha: controls.alpha && alpha,
    duration: seconds(span ? span.end - span.start : total),
  })

  // «Guardar como perfil»: los ajustes efectivos de ahora, con un nombre; queda elegido y en «Mis perfiles».
  const saveProfile = async () => {
    if (profileName === null) return
    setError(null)
    try {
      const r = await post<{ profile: ExportProfile }>('/api/export/profiles', {
        ...bodyFor(container), profile_name: profileName, range: null, folder: null,
      })
      await options.reload()
      setProfileId(r.profile.id)
      setProfileName(null)
      setProfileNote(`Guardado como «${r.profile.name}».`)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }
  const removeProfile = async () => {
    if (!profile?.user || !window.confirm(`¿Borrar el perfil «${profile.name}»? Los de fábrica no se tocan.`)) return
    try {
      await del(`/api/export/profiles/${encodeURIComponent(profile.id)}`)
      await options.reload()
      setProfileId('youtube-1080p')
      setProfileNote(`Perfil «${profile.name}» borrado.`)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const start = async () => {
    setError(null)
    try {
      if (extras.length) {
        const r = await post<{ jobs: { id: string }[] }>('/api/project/export/batch', {
          items: [container, ...extras.filter((c) => c !== container)].map(bodyFor),
        })
        setBatchIds(r.jobs.map((j) => j.id))
      } else {
        const created = await post<{ id: string }>('/api/project/export', bodyFor(container))
        setJobId(created.id)
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const closeOnEscape = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape' && !busy) onClose()
    e.stopPropagation()
  }

  const grouped = useMemo(() => options.data?.profiles ?? [], [options.data])

  return (
    <div className="modal-backdrop" onKeyDown={closeOnEscape}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="Exportar video">
        <div className="panel-head">
          <h2>Exportar video</h2>
          <button className="icon" onClick={onClose} disabled={busy} aria-label="Cerrar">
            <X size={14} aria-hidden />
          </button>
        </div>

        {options.error && <div className="banner error">{options.error}</div>}
        {error && <div className="banner error">{error}</div>}

        {batchIds.length > 0 && (
          <div className="export-run">
            <p>
              <strong>{batchIds.length} exportaciones</strong> <span className="muted small">(también en la pestaña Tareas)</span>
            </p>
            <ul className="batch-list">
              {batchIds.map((id) => {
                const j = jobs.find((x) => x.id === id)
                const res = j?.status === 'done' ? (j.result as unknown as ExportReport) : null
                return (
                  <li key={id}>
                    {res ? (
                      <>
                        <Chip text={res.ok ? 'Verificado' : 'Con problemas'} tone={res.ok ? 'ok' : 'bad'} /> <code>{res.path.split(/[\\/]/).pop()}</code>{' '}
                        <span className="muted small">{mb(res.size_bytes)}</span>
                      </>
                    ) : j?.status === 'failed' ? (
                      <span className="warn-text">{j.error?.user_message ?? 'Falló'}</span>
                    ) : (
                      <>
                        <progress max={1} value={j?.progress ?? 0} /> <span className="muted small">{j?.status === 'running' ? `${Math.round((j.progress ?? 0) * 100)} %` : 'En cola…'}</span>
                      </>
                    )}
                  </li>
                )
              })}
            </ul>
            <div className="row">
              <span className="spacer" />
              <button onClick={() => setBatchIds([])}>Otra exportación</button>
              <button className="primary" onClick={onClose}>
                Cerrar
              </button>
            </div>
          </div>
        )}

        {!job && batchIds.length === 0 && (
          <div className="export-form">
            <section className="export-section export-range" aria-label="Qué exportar">
              <h3>Qué exportar</h3>
              <div className="row wrap" role="radiogroup" aria-label="Qué exportar">
                <label className="check">
                  <input type="radio" name="export-range" checked={rangeMode === 'all'} onChange={() => setRangeMode('all')} />
                  Todo el montaje <span className="muted small">({seconds(total)})</span>
                </label>
                <label className="check">
                  <input type="radio" name="export-range" checked={rangeMode === 'range'} onChange={() => setRangeMode('range')} />
                  Un tramo (entrada y salida)
                </label>
                <label className="check" title={selectedSpan ? '' : 'Selecciona clips en la línea de tiempo'}>
                  <input type="radio" name="export-range" checked={rangeMode === 'selection'} disabled={!selectedSpan}
                    onChange={() => setRangeMode('selection')} />
                  Los clips seleccionados
                </label>
              </div>
              {rangeMode === 'range' && (
                <div className="row wrap">
                  <label className="timecode-field">
                    Entrada
                    <input value={inText} onChange={(e) => setInText(e.target.value)} spellCheck={false} aria-label="Entrada (HH:MM:SS:FF)" />
                  </label>
                  {playhead && <button onClick={() => setInText(tc(playhead()))}>Cabezal</button>}
                  <label className="timecode-field">
                    Salida
                    <input value={outText} onChange={(e) => setOutText(e.target.value)} spellCheck={false} aria-label="Salida (HH:MM:SS:FF)" />
                  </label>
                  {playhead && <button onClick={() => setOutText(tc(playhead()))}>Cabezal</button>}
                </div>
              )}
              {rangeError ? (
                <span className="warn-text small">{rangeError}</span>
              ) : span ? (
                <span className="muted small">
                  De {tc(span.start)} a {tc(span.end)} ({seconds(span.end - span.start)})
                  {rangeMode === 'selection' ? ', con todas las pistas en ese tramo.' : '.'}
                </span>
              ) : null}
            </section>
            <section className="export-section" aria-label="Formato">
              <h3>Formato</h3>
              <div className="row wrap">
                <label className="select-field grow">
                  Perfil
                  <select value={profileId} onChange={(e) => setProfileId(e.target.value)}>
                    <optgroup label="De fábrica">
                      {grouped
                        .filter((p) => !p.user)
                        .map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                    </optgroup>
                    {grouped.some((p) => p.user) && (
                      <optgroup label="Mis perfiles">
                        {grouped
                          .filter((p) => p.user)
                          .map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name}
                            </option>
                          ))}
                      </optgroup>
                    )}
                  </select>
                </label>
                <label className="select-field grow">
                  Formato
                  <select value={container} onChange={(e) => setContainer(e.target.value)} aria-label="Formato del archivo">
                    {(['video', 'gif', 'audio'] as const).map((k) => (
                      <optgroup key={k} label={k === 'video' ? 'Vídeo' : k === 'gif' ? 'Animación' : 'Solo el audio'}>
                        {options.data?.containers
                          ?.filter((c) => c.kind === k)
                          .map((c) => (
                            <option key={c.id} value={c.id} disabled={!c.available} title={c.reason ?? ''}>
                              {c.label}
                              {c.available ? '' : ' — no funciona en este equipo'}
                            </option>
                          ))}
                      </optgroup>
                    ))}
                  </select>
                </label>
              </div>
              {profile?.description && <span className="muted small">{profile.description}</span>}
              {format && !format.available && <span className="warn-text small">{format.reason}</span>}
              {kind === 'gif' && (
                <span className="muted small">
                  GIF animado sin sonido, con una paleta de 256 colores calculada para este montaje. Pesa mucho: úsalo solo para clips cortos.
                </span>
              )}
              {kind === 'audio' && <span className="muted small">Solo la mezcla de sonido del montaje, sin imagen.</span>}
              <div className="row wrap profile-actions">
                {profileName === null ? (
                  <>
                    <button className="link" onClick={() => setProfileName(profile?.user ? profile.name : '')}>
                      Guardar como perfil…
                    </button>
                    {profile?.user && (
                      <button className="link danger" onClick={() => void removeProfile()}>
                        Borrar este perfil
                      </button>
                    )}
                  </>
                ) : (
                  <>
                    <input value={profileName} onChange={(e) => setProfileName(e.target.value)} maxLength={60} autoFocus
                      placeholder="Nombre del perfil" aria-label="Nombre del perfil nuevo" />
                    <button onClick={() => void saveProfile()} disabled={!profileName.trim() || !!sizeError}>
                      Guardar
                    </button>
                    <button onClick={() => setProfileName(null)}>Cancelar</button>
                    <span className="muted small">Guarda el formato, el códec, el tamaño, los fps, la calidad y la sonoridad (no el tramo ni la carpeta).</span>
                  </>
                )}
                {profileNote && <span className="muted small">{profileNote}</span>}
              </div>
              {controls.encoder && (
                <label className="select-field">
                  Codificador
                  <select value={encoder} onChange={(e) => setEncoder(e.target.value)}>
                    {codecs.map((enc) => (
                      <option key={enc.id} value={enc.id} disabled={!enc.available} title={enc.reason ?? ''}>
                        {enc.label}
                        {enc.available ? '' : ' — no disponible'}
                      </option>
                    ))}
                  </select>
                  {/_(nvenc|qsv|amf)$/.test(encoder) && (
                    <span className="muted small">Si la GPU falla al codificar, la exportación se repite sola por CPU y el informe lo dice.</span>
                  )}
                </label>
              )}
              <details className="export-extras">
                <summary>Exportar también en otros formatos{extras.length ? ` (${extras.length})` : ''}</summary>
                <div className="row wrap">
                  {options.data?.containers
                    ?.filter((c) => c.id !== container && c.available)
                    .map((c) => (
                      <label key={c.id} className="check">
                        <input type="checkbox" checked={extras.includes(c.id)}
                          onChange={(e) => setExtras(e.target.checked ? [...extras, c.id] : extras.filter((x) => x !== c.id))} />
                        {c.id.toUpperCase()}
                      </label>
                    ))}
                </div>
                <span className="muted small">Se comprueban todos antes de empezar: si alguno no es posible, no se encola ninguno.</span>
              </details>
            </section>

            {controls.video && (
              <section className="export-section" aria-label="Vídeo">
                <h3>Vídeo</h3>
                <div className="row wrap">
                  <label className="select-field grow">
                    Resolución
                    <select value={sizeMode} onChange={(e) => setSizeMode(e.target.value as typeof sizeMode)}>
                      <option value="profile">Del perfil ({profile ? `${profile.width}×${profile.height}` : '—'})</option>
                      {doc && <option value="project">Del proyecto ({doc.settings.width}×{doc.settings.height})</option>}
                      <option value="custom">Personalizada</option>
                    </select>
                  </label>
                  {sizeMode === 'custom' && (
                    <span className="size-inputs">
                      <input type="number" min={16} max={7680} step={2} value={customW} onChange={(e) => setCustomW(Number(e.target.value))}
                        aria-label="Ancho en píxeles" />
                      ×
                      <input type="number" min={16} max={7680} step={2} value={customH} onChange={(e) => setCustomH(Number(e.target.value))}
                        aria-label="Alto en píxeles" />
                    </span>
                  )}
                  <label className="select-field grow">
                    Fotogramas por segundo
                    <select value={fpsChoice} onChange={(e) => setFpsChoice(e.target.value)}>
                      <option value="">{profile?.fps ? `Los del perfil (${fpsLabel(profile.fps)})` : `Los del proyecto (${fpsLabel(rate)})`}</option>
                      {FPS_CHOICES.map((f, i) => (
                        <option key={f.label} value={i}>
                          {f.label} fps
                        </option>
                      ))}
                    </select>
                  </label>
                  {sizeError && <span className="warn-text small">{sizeError}</span>}
                </div>
                <div className="row">
                  <label className="select-field grow">
                    Calidad
                    <select value={quality} onChange={(e) => setQuality(e.target.value)} disabled={limitBitrate && controls.bitrate}>
                      {Object.entries(QUALITY).map(([k, v]) => (
                        <option key={k} value={k}>
                          {v}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="select-field grow">
                    Encuadre
                    <select value={fit} onChange={(e) => setFit(e.target.value)}>
                      <option value="contain">Barras negras (ver todo)</option>
                      <option value="cover">Llenar el cuadro (recorta)</option>
                    </select>
                  </label>
                </div>
                {controls.bitrate && (
                  <label className="check">
                    <input type="checkbox" checked={limitBitrate} onChange={(e) => setLimitBitrate(e.target.checked)} />
                    Fijar la tasa de bits
                    <input type="number" min={100} max={400000} step={500} value={bitrate} disabled={!limitBitrate}
                      onChange={(e) => setBitrate(Number(e.target.value))} aria-label="Tasa de bits en kb/s" style={{ width: 90 }} />
                    <span className="muted small">kb/s</span>
                  </label>
                )}
                {controls.intermediate && (
                  <span className="muted small">
                    Para seguir editando en otro programa: casi sin pérdida, pero los archivos son muy grandes (decenas de veces un H.264). La
                    calidad elige la variante (alta: ProRes HQ, DNxHR HQ).
                  </span>
                )}
                {controls.alpha && (
                  <div className="select-field">
                    <label className="check">
                      <input type="checkbox" checked={alpha} onChange={(e) => setAlpha(e.target.checked)} />
                      Fondo transparente
                    </label>
                    <span className="muted small">
                      Lo que no cubre ningún clip queda transparente{encoder === 'prores_ks' ? ' (se guarda como ProRes 4444)' : ''}. Las transiciones
                      llevan fondo negro.
                    </span>
                  </div>
                )}
              </section>
            )}

            {controls.audio && (
              <section className="export-section" aria-label="Audio">
                <h3>Audio</h3>
                <div className="row wrap">
                  <label className="select-field grow">
                    Frecuencia
                    <select value={audioRate} onChange={(e) => setAudioRate(e.target.value)}>
                      <option value="">La del proyecto ({doc?.settings.sample_rate ?? 48000} Hz)</option>
                      <option value="44100" disabled={!controls.rate44}>
                        44 100 Hz{controls.rate44 ? '' : ' (Opus solo admite 48 000)'}
                      </option>
                      <option value="48000">48 000 Hz</option>
                    </select>
                  </label>
                  <label className="select-field grow">
                    Canales
                    <select value={audioChannels} onChange={(e) => setAudioChannels(Number(e.target.value))}>
                      <option value={2}>Estéreo</option>
                      <option value={1}>Mono</option>
                    </select>
                  </label>
                  {controls.audioBitrate && (
                    <label className="select-field grow">
                      Tasa del audio
                      <select value={audioKbps} onChange={(e) => setAudioKbps(Number(e.target.value))}>
                        {[64, 96, 128, 160, 192, 256, 320].map((k) => (
                          <option key={k} value={k}>
                            {k} kb/s
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                </div>
                <label className="select-field">
                  Sonoridad
                  <select value={loudness} onChange={(e) => setLoudness(e.target.value)}>
                    <option value="">Sin normalizar (el volumen queda como está)</option>
                    <option value="-14">−14 LUFS · YouTube, Instagram, TikTok</option>
                    <option value="-16">−16 LUFS · podcast y voz</option>
                    <option value="-23">−23 LUFS · televisión (EBU R128)</option>
                  </select>
                  {loudness && (
                    <span className="muted small">
                      Se mide la mezcla y se ajusta con una ganancia constante (sin comprimir) y un límite de pico real de −1 dBTP; después se mide el
                      archivo exportado para comprobarlo.
                    </span>
                  )}
                </label>
              </section>
            )}

            <section className="export-section" aria-label="Subtítulos y capítulos">
              <h3>Subtítulos y capítulos</h3>
              <fieldset className="subtitle-options" disabled={cueCount === 0}>
                {cueCount === 0 ? (
                  <p className="muted small">No hay subtítulos visibles en el montaje (genera la transcripción en la pestaña Subtítulos).</p>
                ) : (
                  <>
                    {controls.burn && (
                      <label className="select-field">
                        En el video
                        <select value={subtitles} onChange={(e) => setSubtitles(e.target.value as 'none' | 'burn' | 'track')}>
                          <option value="none">No incluir</option>
                          <option value="burn">Grabados en la imagen (siempre visibles, con el estilo elegido)</option>
                          {controls.track && <option value="track">Pista seleccionable (el reproductor los activa o desactiva)</option>}
                        </select>
                      </label>
                    )}
                    <div className="row wrap">
                      <span className="muted small">Guardar también como archivo:</span>
                      {['srt', 'vtt', 'ass'].map((f) => (
                        <label key={f} className="check">
                          <input type="checkbox" checked={sidecars.includes(f)}
                            onChange={(e) => setSidecars(e.target.checked ? [...sidecars, f] : sidecars.filter((x) => x !== f))} />
                          {f.toUpperCase()}
                        </label>
                      ))}
                    </div>
                  </>
                )}
              </fieldset>
              {controls.chapters && (
                <label className="check" title={markerCount === 0 ? 'Añade marcadores en la línea de tiempo (tecla M): cada uno abre un capítulo' : ''}>
                  <input type="checkbox" checked={chapters && markerCount > 0} disabled={markerCount === 0}
                    onChange={(e) => setChapters(e.target.checked)} />
                  Capítulos desde los marcadores
                  <span className="muted small">
                    {markerCount === 0 ? ' (no hay marcadores)' : ` (${markerCount} marcador${markerCount === 1 ? '' : 'es'}: los reproductores dejan saltar entre partes)`}
                  </span>
                </label>
              )}
            </section>

            <section className="export-section" aria-label="Destino">
              <h3>Destino</h3>
              <label className="select-field">
                Nombre del archivo
                <input value={name} onChange={(e) => setName(e.target.value)} />
              </label>
              <div className="select-field">
                Carpeta
                <div className="row">
                  {bridge().pickFolder ? (
                    <>
                      <code className="grow export-folder">{folder.trim() || options.data?.exports_dir}</code>
                      <button onClick={() => void bridge().pickFolder!().then((f) => f && chooseFolder(f))}>Cambiar…</button>
                    </>
                  ) : (
                    <input className="grow" value={folder} onChange={(e) => chooseFolder(e.target.value)} placeholder={options.data?.exports_dir}
                      aria-label="Carpeta de destino (ruta completa)" spellCheck={false} />
                  )}
                  {folder.trim() && (
                    <button className="link" onClick={() => chooseFolder('')}>
                      Usar la predeterminada
                    </button>
                  )}
                </div>
              </div>
            </section>

            {controls.segments && (
              <details className="export-extras">
                <summary>Avanzado</summary>
                <label className="select-field">
                  Exportar por segmentos
                  <select value={segments} onChange={(e) => setSegments(e.target.value)}>
                    <option value="auto">Automático (montajes de más de 90 s con cortes)</option>
                    <option value="on">Siempre que se pueda</option>
                    <option value="off">Nunca (todo de una vez)</option>
                  </select>
                  <span className="muted small">
                    Parte el video en trozos por los cortes y guarda cada uno: al volver a exportar solo se recodifican los que cambiaron.
                    {cache && cache.files > 0 && (
                      <>
                        {' '}
                        Caché: {mb(cache.bytes)}.{' '}
                        <button className="link" onClick={() => void del('/api/exports/cache').then(loadCache)}>
                          Vaciar
                        </button>
                      </>
                    )}
                  </span>
                </label>
              </details>
            )}

            <section className="export-section export-summary" aria-label="Resumen">
              <h3>Resumen</h3>
              <p className="summary-line">{summary}</p>
            <p className="export-estimate" aria-live="polite">
              <span className="muted">Tamaño estimado:</span>{' '}
              {estimateError ? (
                <span className="warn-text">{estimateError}</span>
              ) : measured ? (
                <>
                  <strong>{estimateText(measured)}</strong>{' '}
                  <span className="muted small">(medido con {measured.samples} muestra{measured.samples === 1 ? '' : 's'} del montaje)</span>
                </>
              ) : measuring && measuring.status !== 'failed' && measuring.status !== 'cancelled' ? (
                <span className="muted">midiendo muestras… {Math.round((measuring.progress ?? 0) * 100)} %</span>
              ) : measuring?.status === 'failed' ? (
                <span className="warn-text">{measuring.error?.user_message ?? 'No se pudo medir.'}</span>
              ) : estimate?.method === 'bitrate' ? (
                <>
                  <strong>{estimateText(estimate)}</strong> <span className="muted small">(por la tasa de bits)</span>
                </>
              ) : estimate ? (
                <>
                  <span className="muted small">depende de la imagen y el sonido.</span>{' '}
                  <button className="link" onClick={() => void measure()}>
                    Calcular
                  </button>{' '}
                  <span className="muted small">(exporta unas muestras cortas y las mide)</span>
                </>
              ) : (
                <span className="muted">—</span>
              )}
            </p>
            <p className="muted small">
              La exportación se verifica al terminar (duración, dimensiones, fotogramas por segundo, pistas y decodificación completa).
            </p>
            </section>
            <div className="row">
              <span className="spacer" />
              <button onClick={onClose}>Cancelar</button>
              <button className="primary" onClick={() => void start()}
                disabled={!profile || !encoder || !name.trim() || !!rangeError || !!sizeError}>
                Exportar
              </button>
            </div>
          </div>
        )}

        {job && (
          <div className="export-run">
            {busy && (
              <>
                <p>
                  {job.status === 'queued' ? 'En cola…' : job.status === 'cancelling' ? 'Cancelando…' : 'Exportando…'}{' '}
                  <span className="muted">
                    {Math.round(job.progress * 100)} % {eta(job.eta_s)}
                  </span>
                </p>
                <progress max={1} value={job.progress} />
                <div className="row">
                  <span className="spacer" />
                  <button onClick={() => void cancelJob(job.id)} disabled={job.status === 'cancelling'}>
                    Cancelar exportación
                  </button>
                </div>
              </>
            )}
            {job.status === 'failed' && (
              <>
                <div className="banner error">{job.error?.user_message ?? 'La exportación falló.'}</div>
                {job.error?.detail && <p className="muted small">{job.error.detail}</p>}
                <div className="row">
                  <span className="spacer" />
                  <button onClick={() => setJobId(null)}>Volver</button>
                </div>
              </>
            )}
            {job.status === 'cancelled' && (
              <>
                <p>Exportación cancelada. No se guardó ningún archivo.</p>
                <div className="row">
                  <span className="spacer" />
                  <button onClick={() => setJobId(null)}>Volver</button>
                </div>
              </>
            )}
            {report && (
              <>
                <div className="row">
                  <Chip text={report.ok ? 'Verificado' : 'Con problemas'} tone={report.ok ? 'ok' : 'bad'} />
                  <strong>Exportación terminada</strong>
                </div>
                {report.fallback && (
                  <div className="banner warn">
                    La GPU no pudo codificar ({report.fallback.reason}). Se repitió por CPU con{' '}
                    {report.fallback.to === 'libx265' ? 'H.265' : 'H.264'} y el archivo es correcto, pero tardó más.
                  </div>
                )}
                <dl className="info">
                  <dt>Archivo</dt>
                  <dd>
                    <code>{report.path}</code>
                  </dd>
                  <dt>Tamaño</dt>
                  <dd>{mb(report.size_bytes)}</dd>
                  {report.range && (
                    <>
                      <dt>Tramo</dt>
                      <dd>
                        {tc(report.range[0])} → {tc(report.range[1])}
                      </dd>
                    </>
                  )}
                  <dt>Duración</dt>
                  <dd>
                    {report.duration_s} s (montaje: {report.expected_duration_s} s)
                  </dd>
                  <dt>Video</dt>
                  <dd>
                    {report.video
                      ? `${report.video.codec.toUpperCase()} ${report.video.width}×${report.video.height}${report.video.codec === 'gif' ? '' : ` · ${report.video.fps} fps`}${report.video.alpha ? ' · con transparencia' : ''}`
                      : 'sin video'}
                  </dd>
                  <dt>Subtítulos</dt>
                  <dd>
                    {report.subtitles?.length ? `pista seleccionable (${report.subtitles[0].codec}, ${report.subtitles[0].language})` : 'ninguna pista'}
                    {report.sidecars?.length ? ` · archivos: ${report.sidecars.map((p) => p.split(/[\\/]/).pop()).join(', ')}` : ''}
                  </dd>
                  {report.segments && (
                    <>
                      <dt>Segmentos</dt>
                      <dd>
                        {report.segments.total} trozos: {report.segments.cached} reutilizados de la caché y {report.segments.rendered} recodificados ({report.segments.total_s} s en total)
                      </dd>
                    </>
                  )}
                  <dt>Audio</dt>
                  <dd>{report.audio ? `${report.audio.codec.toUpperCase()} · ${report.audio.channels} canales · ${report.audio.sample_rate} Hz` : 'sin audio (el montaje no tiene sonido)'}</dd>
                  {report.loudness && (
                    <>
                      <dt>Sonoridad</dt>
                      <dd>
                        {report.loudness.normalized ? (
                          <>
                            {report.loudness.input_lufs?.toFixed(1).replace('.', ',')} → <strong>{report.loudness.achieved_lufs?.toFixed(1).replace('.', ',')} LUFS</strong> (objetivo{' '}
                            {report.loudness.target_lufs} LUFS · pico real {report.loudness.true_peak_dbtp?.toFixed(1).replace('.', ',')} dBTP){' '}
                            <Chip text={report.loudness.within_tolerance ? 'Dentro de ±1 LU' : 'Fuera de ±1 LU'} tone={report.loudness.within_tolerance ? 'ok' : 'warn'} />
                          </>
                        ) : (
                          'El audio es casi silencio: no se normalizó.'
                        )}
                      </dd>
                    </>
                  )}
                </dl>
                {report.path.toLowerCase().endsWith('.gif') ? (
                  <img className="export-player" src={exportUrl(job.id)} alt="GIF exportado" />
                ) : report.video && BROWSER_CANT_PLAY.includes(report.video.codec) ? (
                  <p className="muted small">
                    El navegador no reproduce {report.video.codec.toUpperCase()}: ábrelo en tu programa de edición (está verificado igualmente).
                  </p>
                ) : report.video ? (
                  <video className="export-player" src={exportUrl(job.id)} controls preload="metadata" />
                ) : (
                  <audio src={exportUrl(job.id)} controls preload="metadata" />
                )}
                <div className="row">
                  <button onClick={() => void navigator.clipboard?.writeText(report.path)}>Copiar ruta</button>
                  {bridge().revealPath && <button onClick={() => void bridge().revealPath!(report.path)}>Mostrar en la carpeta</button>}
                  <span className="spacer" />
                  <button onClick={() => setJobId(null)}>Otra exportación</button>
                  <button className="primary" onClick={onClose}>
                    Cerrar
                  </button>
                </div>
              </>
            )}
          </div>
        )}

        {!busy && past.length > 0 && (
          <details className="past">
            <summary>Exportaciones anteriores de este proyecto ({past.length})</summary>
            <ul>
              {past.map((p) => (
                <li key={p.job_id}>
                  <button className="link" onClick={() => setPlaying(playing === p.job_id ? null : p.job_id)}>
                    {playing === p.job_id ? 'Ocultar' : 'Reproducir'}
                  </button>
                  <code>{p.path.split(/[\\/]/).pop()}</code>
                  <span className="muted small">
                    {p.video ? `${p.video.width}×${p.video.height}` : 'solo audio'} · {mb(p.size_bytes)}
                  </span>
                  {playing === p.job_id && <video className="export-player" src={exportUrl(p.job_id)} controls />}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </div>
  )
}
