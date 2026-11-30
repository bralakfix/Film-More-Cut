import { useState } from 'react'
import { post } from '../../api/client'
import type { CapabilityReport, SystemInfo } from '../../api/types'
import { Chip } from '../../shared/Chip'
import { CAPABILITY_LABEL, summarize } from '../../shared/status'
import { useApi } from '../../shared/useApi'
import { HardwareCard } from './HardwareCard'

export interface CacheBucketInfo {
  bytes: number
  files: number
}

export interface CacheStatus {
  total_bytes: number
  quota_bytes: number
  total_files: number
  buckets: {
    media: CacheBucketInfo
    segments: CacheBucketInfo
    preview: CacheBucketInfo
    scenes: CacheBucketInfo
  }
}

export interface VramModelStatus {
  id: string
  name: string
  kind: string
  est_vram_mb: number
  installed: boolean
  device: 'gpu' | 'cpu'
  fits: boolean
  free_mb: number
  usable_mb: number
  total_mb: number
  warning: string | null
}

export interface VramReport {
  margin_mb: number
  models: VramModelStatus[]
}

export function formatCacheBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1).replace('.', ',')} KB`
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1).replace('.', ',')} MB`
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2).replace('.', ',')} GB`
}

export function SystemPanel() {
  const system = useApi<SystemInfo>('/api/system')
  const caps = useApi<CapabilityReport>('/api/capabilities')
  const cache = useApi<CacheStatus>('/api/system/cache')
  const vram = useApi<VramReport>('/api/system/vram')
  const [evicting, setEvicting] = useState(false)
  const [evictNote, setEvictNote] = useState<string | null>(null)
  const capabilities = caps.data?.capabilities ?? []
  const summary = summarize(capabilities.map((c) => c.status))

  const handleEvict = async () => {
    setEvicting(true)
    setEvictNote(null)
    try {
      const res = await post<{ removed_files: number; freed_bytes: number }>('/api/system/cache/evict', {
        max_bytes: 0,
        keep_open_project: true,
      })
      setEvictNote(`Se liberaron ${formatCacheBytes(res.freed_bytes)} (${res.removed_files} archivos).`)
      void cache.reload()
    } catch (e) {
      setEvictNote(e instanceof Error ? e.message : String(e)) // p. ej. hay tareas en marcha usando la caché
    } finally {
      setEvicting(false)
    }
  }

  return (
    <>
      {system.error && <div className="banner error">No se pudo leer el equipo: {system.error}</div>}
      {system.data && (
        <section className="card">
          <h2>Equipo</h2>
          <div className="grid">
            <Stat label="Procesador" value={`${system.data.cpu.cores} núcleos / ${system.data.cpu.threads} hilos`} />
            <Stat label="Memoria" value={`${system.data.ram.total_gb} GB (${system.data.ram.available_gb} GB libres)`} />
            {system.data.gpus.map((g) => (
              <Stat key={g.name} label="GPU" value={`${g.name} · ${Math.round(g.vram_total_mb / 1024)} GB VRAM`} />
            ))}
            <Stat
              label="Disco del proyecto"
              value={`${system.data.storage.free_gb} GB libres de ${system.data.storage.total_gb} GB`}
            />
          </div>
          <p className="muted">
            Raíz: <code>{system.data.storage.root}</code>
          </p>
        </section>
      )}

      <HardwareCard />

      {cache.data && (
        <section className="card" data-testid="system-cache-card">
          <h2>Caché y almacenamiento temporal</h2>
          <div className="toolbar">
            <span>
              Total en caché: <strong>{formatCacheBytes(cache.data.total_bytes)}</strong> ({cache.data.total_files} archivos) · Cuota:{' '}
              {formatCacheBytes(cache.data.quota_bytes)}
            </span>
            <button disabled={evicting || cache.data.total_files === 0} onClick={() => void handleEvict()}>
              {evicting ? 'Limpiando…' : 'Limpiar caché'}
            </button>
          </div>
          {evictNote && <p className="muted small">{evictNote}</p>}
          <div className="grid">
            <Stat
              label="Medios derivados"
              value={`${formatCacheBytes(cache.data.buckets.media.bytes)} (${cache.data.buckets.media.files})`}
            />
            <Stat
              label="Segmentos de render"
              value={`${formatCacheBytes(cache.data.buckets.segments.bytes)} (${cache.data.buckets.segments.files})`}
            />
            <Stat
              label="Vistas previas"
              value={`${formatCacheBytes(cache.data.buckets.preview.bytes)} (${cache.data.buckets.preview.files})`}
            />
            <Stat
              label="Escenas gráficas"
              value={`${formatCacheBytes(cache.data.buckets.scenes.bytes)} (${cache.data.buckets.scenes.files})`}
            />
          </div>
        </section>
      )}

      {vram.data && vram.data.models.length > 0 && (
        <section className="card" data-testid="system-vram-card">
          <h2>Presupuesto de VRAM por modelo IA</h2>
          <p className="muted small">
            Margen de reserva para sistema y visor WebGL: {vram.data.margin_mb} MB. Si la VRAM libre no alcanza, el motor pasa a CPU automáticamente.
          </p>
          <table>
            <thead>
              <tr>
                <th>Modelo</th>
                <th>VRAM estimada</th>
                <th>Ejecución</th>
                <th>Estado</th>
              </tr>
            </thead>
            <tbody>
              {vram.data.models.map((m) => (
                <tr key={m.id}>
                  <td>
                    {m.name}
                    <br />
                    <code>{m.id}</code>
                  </td>
                  <td>{m.est_vram_mb > 0 ? `${m.est_vram_mb} MB` : 'CPU nativo'}</td>
                  <td>{m.device.toUpperCase()}</td>
                  <td>{m.warning ?? 'Cabe en VRAM'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      <section className="card">
        <h2>Capacidades y modo sin conexión</h2>
        <div className="toolbar">
          <span>
            {caps.loading
              ? 'Detectando capacidades (incluye una prueba real de codificación)…'
              : `${summary.ready} de ${summary.total} funciones listas sin conexión · ${summary.pending} pendientes`}
          </span>
          <button disabled={caps.loading} onClick={() => void caps.reload('/api/capabilities?refresh=true')}>
            Volver a detectar
          </button>
        </div>
        {caps.error && <div className="banner error">{caps.error}</div>}
        <table>
          <thead>
            <tr>
              <th>Función</th>
              <th>Módulo</th>
              <th>Dispositivo</th>
              <th>Estado</th>
              <th>Detalle</th>
            </tr>
          </thead>
          <tbody>
            {capabilities.map((c) => {
              const label = CAPABILITY_LABEL[c.status]
              return (
                <tr key={c.id}>
                  <td>
                    {c.title}
                    <br />
                    <code>{c.id}</code>
                  </td>
                  <td>{c.module}</td>
                  <td>{c.device === 'gpu' ? 'GPU' : c.device === 'cpu' ? 'CPU' : '—'}</td>
                  <td>
                    <Chip text={label.text} tone={label.tone} />
                  </td>
                  <td className="reason">{c.reason ?? c.version ?? ''}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </section>
    </>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="stat">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
    </div>
  )
}
