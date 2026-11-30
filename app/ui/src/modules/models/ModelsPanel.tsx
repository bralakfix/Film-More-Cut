import { Fragment, useEffect, useState } from 'react'
import { del, post } from '../../api/client'
import type { Job, ModelInfo, ModelsListing } from '../../api/types'
import { Chip } from '../../shared/Chip'
import { useApi } from '../../shared/useApi'
import { useProject } from '../../state/project'
import { USABLE } from '../toolbox/filter'
import { downloadSize, formatBytes } from '../captions/helpers'

const STATE: Record<ModelInfo['status']['state'], { text: string; tone: string }> = {
  installed: { text: 'Instalado', tone: 'ok' },
  outdated: { text: 'Versión anterior', tone: 'warn' },
  partial: { text: 'Descarga a medias', tone: 'warn' },
  corrupt: { text: 'Dañado', tone: 'bad' },
  not_installed: { text: 'No instalado', tone: 'off' },
}

const KIND_ORDER: Record<ModelInfo['kind'], number> = { asr: 0, gpu: 1, llm: 2, runtime: 3, vision: 4, denoise: 5, diarization: 6 }
const KIND_TITLE: Record<ModelInfo['kind'], string> = {
  asr: 'Voz (transcripción)',
  llm: 'Lenguaje (edición asistida)',
  runtime: 'Programas necesarios',
  vision: 'Imagen (reencuadre por caras)',
  denoise: 'Audio (reducción de ruido)',
  diarization: 'Voz (separar hablantes)',
  gpu: 'GPU NVIDIA (transcribir más rápido)',
}

/** Hay una GPU NVIDIA pero faltan sus bibliotecas (el instalador ya no las lleva, ADR-0017): se ofrece la descarga. */
export const offerCudaLibs = (l: Pick<ModelsListing, 'gpu' | 'cuda_libs'>): boolean => !!l.gpu && !l.cuda_libs

/** De dónde se descarga: repositorio de Hugging Face o el servidor de la versión publicada. */
const sourceLabel = (m: ModelInfo): string => {
  if (m.source.type === 'huggingface') return `huggingface.co/${m.source.repo}`
  const url = m.files.find((f) => f.url)?.url
  return url ? url.replace(/^https:\/\//, '').replace(/\/[^/]*$/, '') : 'servidor de la versión'
}

/** Pregunta antes de desinstalar. Una versión anterior (`outdated`) ya no está en el catálogo: no se promete que esa
 *  misma versión se pueda volver a descargar, solo la del catálogo (etapa 9). */
export function uninstallQuestion(m: Pick<ModelInfo, 'name' | 'download_bytes' | 'source' | 'status'>): string {
  const frees = `Libera ${formatBytes(m.status.installed_bytes || m.download_bytes)}`
  if (m.status.state !== 'outdated') return `¿Desinstalar ${m.name}? ${frees}; se puede volver a descargar.`
  const old = (m.status.installed_revision ?? '').slice(0, 8) || 'anterior'
  return (
    `¿Desinstalar ${m.name}? ${frees}. La versión instalada (${old}) ya no está en el catálogo y no se podrá volver a descargar; ` +
    `solo se podrá descargar la versión actual (${m.source.revision.slice(0, 8)}, ${downloadSize(m.download_bytes)}).`
  )
}

/** Se puede usar: instalado al día o una versión anterior completa (`outdated`, etapa 9). */
const usable = (m: ModelInfo): boolean => USABLE.includes(m.status.state)

const isActive = (j: Job) => ['queued', 'running', 'cancelling'].includes(j.status)

/** Catálogo de modelos de voz locales: descarga con autorización explícita, verificación y selección. */
export function ModelsPanel() {
  const { jobs, cancelJob, setError } = useProject()
  const listing = useApi<ModelsListing>('/api/models')
  const [confirming, setConfirming] = useState<string | null>(null)
  const [accepted, setAccepted] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)

  const modelJobs = jobs.filter((j) => j.type.startsWith('models.'))
  // Se recarga el catálogo cuando termina una descarga o verificación.
  const finished = modelJobs.filter((j) => !isActive(j)).map((j) => `${j.id}:${j.status}`).join(',')
  useEffect(() => {
    void listing.reload()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [finished])

  const run = async (fn: () => Promise<unknown>) => {
    setError(null)
    try {
      await fn()
      await listing.reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  if (listing.error) return <div className="banner error">{listing.error}</div>
  if (!listing.data) return <p className="muted">Cargando modelos…</p>
  const data = listing.data
  const sorted = data.models.slice().sort((a, b) => KIND_ORDER[a.kind] - KIND_ORDER[b.kind])

  return (
    <div className="models">
      <p className="muted small">
        Los modelos se ejecutan en este equipo. La descarga es la única conexión de red de esta función y solo ocurre cuando
        tú la confirmas; después, la transcripción funciona sin conexión. Carpeta: <code>{data.models_dir}</code>
        {data.gpu && (
          <>
            {' '}
            · GPU: {data.gpu.name} ({Math.round(data.gpu.vram_free_mb / 1024 * 10) / 10} GB de VRAM libres)
          </>
        )}
      </p>
      {offerCudaLibs(data) && (
        <div className="banner warn small" role="status">
          Tienes una GPU NVIDIA ({data.gpu?.name}), pero faltan sus bibliotecas: la transcripción va por CPU, más despacio.
          Descarga «Bibliotecas de NVIDIA para la GPU» (más abajo) para usarla.
        </div>
      )}
      {notice && (
        <div className="banner small" role="status">
          {notice}{' '}
          <button className="link" onClick={() => setNotice(null)}>
            Cerrar
          </button>
        </div>
      )}
      {sorted.map((m, i) => {
        const dl = modelJobs.find((j) => j.type === 'models.download' && (j.params as { model_id?: string }).model_id === m.id && isActive(j))
        const verify = modelJobs.find((j) => j.type === 'models.verify' && (j.params as { model_id?: string }).model_id === m.id && isActive(j))
        const st = STATE[m.status.state]
        return (
          <Fragment key={m.id}>
          {(i === 0 || sorted[i - 1].kind !== m.kind) && <h3 className="models-kind">{KIND_TITLE[m.kind]}</h3>}
          <section className="card model-card">
            <div className="row">
              <strong>{m.name}</strong>
              <Chip text={st.text} tone={st.tone} />
              {m.active && <Chip text="En uso" tone="info" />}
              <span className="spacer" />
              <span className="muted small">{downloadSize(m.download_bytes)}</span>
            </div>
            <dl className="info">
              <dt>Licencia</dt>
              <dd>{m.license}</dd>
              {m.languages && (
                <>
                  <dt>Idiomas</dt>
                  <dd>{m.languages}</dd>
                </>
              )}
              {m.est_vram_mb !== undefined && m.est_ram_mb !== undefined && (
                <>
                  <dt>Memoria</dt>
                  <dd>
                    ~{(m.est_vram_mb / 1024).toFixed(1)} GB de VRAM en GPU · ~{(m.est_ram_mb / 1024).toFixed(1)} GB de RAM en CPU (estimado)
                  </dd>
                </>
              )}
              <dt>Calidad</dt>
              <dd className="wrap">{m.quality}</dd>
              <dt>Límites</dt>
              <dd className="wrap">{m.limitations}</dd>
              <dt>Uso</dt>
              <dd className="wrap">{m.role}</dd>
              <dt>Origen</dt>
              <dd className="wrap">
                {sourceLabel(m)} · {m.source.type === 'url' ? 'versión' : 'revisión'} <code>{m.source.revision.slice(0, 8)}</code> (verificada por SHA-256)
              </dd>
            </dl>
            {m.status.reason && (
              <p className={`${m.status.state === 'outdated' ? 'warn-text' : 'bad-text'} small`}>
                {m.status.reason}
                {m.status.state === 'outdated' && m.status.structure_checked === false &&
                  ' Solo se pudieron comprobar los archivos que el programa abre; «Verificar integridad» revisa lo demás que se pueda.'}
              </p>
            )}

            {dl && (
              <div className="row">
                <progress max={1} value={dl.progress} />
                <span className="muted small">{Math.round(dl.progress * 100)} %</span>
                <button className="link" onClick={() => void cancelJob(dl.id)}>
                  Cancelar
                </button>
              </div>
            )}
            {verify && (
              <div className="row small">
                <progress max={1} value={verify.progress} /> Verificando… {Math.round(verify.progress * 100)} %
              </div>
            )}

            {confirming === m.id && !dl && (
              <div className="confirm-box" role="group" aria-label={`Confirmar la descarga de ${m.name}`}>
                <p>
                  Se descargarán <strong>{downloadSize(m.download_bytes)}</strong> ({m.download_bytes.toLocaleString('es-MX')} bytes) desde{' '}
                  <code>{sourceLabel(m)}</code> a <code>{data.models_dir}</code>. No se envía ningún dato tuyo.
                  {(m.kind === 'runtime' || m.kind === 'diarization' || m.kind === 'gpu') && ' Los archivos comprimidos se verifican y se descomprimen en esa carpeta (ocupan más al descomprimirse).'}
                </p>
                <label className="check">
                  <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
                  Acepto la licencia {m.license} y confirmo la descarga de {downloadSize(m.download_bytes)}.
                </label>
                <div className="row">
                  <button
                    className="primary"
                    disabled={!accepted}
                    onClick={() =>
                      void run(async () => {
                        await post(`/api/models/${m.id}/download`, { accept_license: true, accept_bytes: m.download_bytes })
                        setConfirming(null)
                        setAccepted(false)
                      })
                    }
                  >
                    Descargar
                  </button>
                  <button
                    onClick={() => {
                      setConfirming(null)
                      setAccepted(false)
                    }}
                  >
                    Cancelar
                  </button>
                </div>
              </div>
            )}

            <div className="row">
              {/* Una versión anterior no se descarga encima: la actualización segura llega en una fase posterior (etapa 9). */}
              {!usable(m) && !dl && confirming !== m.id && (
                <button
                  className="primary"
                  onClick={() => {
                    setConfirming(m.id)
                    setAccepted(false)
                  }}
                >
                  {m.status.state === 'partial' ? 'Reanudar descarga…' : 'Descargar…'}
                </button>
              )}
              {usable(m) && !m.active && (m.kind === 'asr' || m.kind === 'llm') && (
                <button onClick={() => void run(() => post('/api/models/active', { model_id: m.id }))}>Usar este modelo</button>
              )}
              {usable(m) && !verify && (
                <button
                  onClick={() =>
                    void run(async () => {
                      const job = await post<Job>(`/api/models/${m.id}/verify`)
                      setNotice(`Verificando ${m.name}… el resultado aparece en la pestaña Tareas.`)
                      return job
                    })
                  }
                >
                  Verificar integridad
                </button>
              )}
              {m.status.state !== 'not_installed' && !dl && (
                <button
                  className="danger"
                  onClick={() => {
                    if (window.confirm(uninstallQuestion(m))) {
                      void run(() => del(`/api/models/${m.id}`))
                    }
                  }}
                >
                  Desinstalar
                </button>
              )}
            </div>
            {modelJobs
              .filter((j) => j.type === 'models.verify' && (j.params as { model_id?: string }).model_id === m.id && j.status === 'done')
              .slice(0, 1)
              .map((j) => {
                const r = j.result as { ok: boolean; problems: string[] } | null
                return (
                  <p key={j.id} className={`small ${r?.ok ? 'ok-text' : 'bad-text'}`}>
                    Última verificación: {r?.ok ? 'todos los archivos coinciden con su hash SHA-256.' : r?.problems.join(' ')}
                  </p>
                )
              })}
          </section>
          </Fragment>
        )
      })}
    </div>
  )
}
