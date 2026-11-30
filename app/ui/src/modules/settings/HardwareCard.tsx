import { useState } from 'react'
import { put } from '../../api/client'
import { useApi } from '../../shared/useApi'

export type HardwareProfile = 'basico' | 'medio' | 'alto'
export type HardwareChoice = 'auto' | HardwareProfile

export interface HardwareTuning {
  heavy_jobs: number
  proxy_height: number
  light_ai: boolean
}

export interface HardwareStatus {
  detected: {
    profile: HardwareProfile
    reason: string
    reasons: string[]
    cpu_ai_available: boolean
    cpu_ai_reason: string | null
  }
  choice: HardwareChoice
  profile: HardwareProfile | null
  tuning: HardwareTuning
  limits?: HardwareLimits
  limits_range?: {
    heavy_jobs: [number, number]
    ai_threads: [number, number]
    min_free_ram_mb: [number, number]
    default_min_free_ram_mb: number
  }
}

/** Límites del usuario encima del perfil (etapa 13). null = automático. */
export interface HardwareLimits {
  heavy_jobs: number | null
  gpu_for_ai: boolean
  ai_threads: number | null
  min_free_ram_mb: number | null
}

/** Opciones de hilos: pares hasta el máximo del equipo, más el máximo (p. ej. 12 hilos → 2, 4, 6, 8, 10, 12). */
export function threadOptions(max: number): number[] {
  const out: number[] = []
  for (let n = 2; n < max; n += 2) out.push(n)
  if (max >= 1) out.push(max)
  return out
}

export const RAM_OPTIONS_MB = [0, 1024, 2048, 3072, 4096]

export function ramLabel(mb: number): string {
  return mb === 0 ? 'No esperar' : `${(mb / 1024).toLocaleString('es-ES', { maximumFractionDigits: 1 })} GB`
}

export const PROFILE_NAMES: Record<HardwareProfile, string> = { basico: 'Básico', medio: 'Medio', alto: 'Alto' }

/** Lo que cambia el perfil, en frases para el usuario. */
export function tuningLines(t: HardwareTuning): string[] {
  return [
    t.heavy_jobs === 1
      ? 'Una tarea pesada a la vez (exportar, transcribir, crear proxys…): las demás esperan en la cola.'
      : `Hasta ${t.heavy_jobs} tareas pesadas a la vez.`,
    `Proxys de edición de ${t.proxy_height}p${t.proxy_height < 540 ? ' (más ligeros para el visor; los ya creados en 540p se rehacen al usarlos)' : ''}.`,
    t.light_ai
      ? 'Modelos de IA ligeros por defecto: Whisper small para transcribir y el más pequeño de los de texto, Qwen3 1.7B (si están instalados y no has elegido otros).'
      : 'Modelos de IA por defecto según la GPU: con NVIDIA, los más capaces.',
  ]
}

/** «Reparto de recursos» (etapa 13): cada valor en «Automático» usa el del perfil. */
function LimitsForm({
  limits,
  range,
  saving,
  onChange,
}: {
  limits: HardwareLimits
  range: NonNullable<HardwareStatus['limits_range']>
  saving: boolean
  onChange: (changes: Partial<HardwareLimits>) => void
}) {
  const num = (v: string) => (v === 'auto' ? null : Number(v))
  const heavy: number[] = []
  for (let n = range.heavy_jobs[0]; n <= range.heavy_jobs[1]; n++) heavy.push(n)
  return (
    <fieldset className="limits" disabled={saving}>
      <legend>Reparto de recursos</legend>
      <label className="select-field">
        Tareas pesadas a la vez
        <select value={limits.heavy_jobs ?? 'auto'} onChange={(e) => onChange({ heavy_jobs: num(e.target.value) })}>
          <option value="auto">Automático (según el perfil)</option>
          {heavy.map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>
      </label>
      <label className="select-field">
        Usar la GPU para la IA
        <select value={limits.gpu_for_ai ? 'yes' : 'no'} onChange={(e) => onChange({ gpu_for_ai: e.target.value === 'yes' })}>
          <option value="yes">Sí, para lo pesado (transcribir y el modelo de lenguaje)</option>
          <option value="no">No, usar solo la CPU y la RAM</option>
        </select>
      </label>
      <label className="select-field">
        Hilos de CPU para la IA
        <select value={limits.ai_threads ?? 'auto'} onChange={(e) => onChange({ ai_threads: num(e.target.value) })}>
          <option value="auto">Automático (lo decide cada motor)</option>
          {threadOptions(range.ai_threads[1]).map((n) => (
            <option key={n} value={n}>
              {n} de {range.ai_threads[1]}
            </option>
          ))}
        </select>
      </label>
      <label className="select-field">
        RAM libre para empezar otra tarea pesada
        <select value={limits.min_free_ram_mb ?? 'auto'} onChange={(e) => onChange({ min_free_ram_mb: num(e.target.value) })}>
          <option value="auto">Automático ({ramLabel(range.default_min_free_ram_mb)})</option>
          {RAM_OPTIONS_MB.map((mb) => (
            <option key={mb} value={mb}>
              {ramLabel(mb)}
            </option>
          ))}
        </select>
      </label>
      <p className="muted small">
        Sin la GPU, transcribir y el modelo de lenguaje van más lentos pero dejan la tarjeta libre. Exportar con NVENC
        no cambia: usa un bloque aparte de la GPU. Si falta RAM, la tarea espera en la cola («Esperando memoria libre…»)
        en vez de fallar. Los cambios valen para las tareas que empiecen después.
      </p>
    </fieldset>
  )
}

/** «Este equipo» (ADR-0017): perfil detectado, lo que ajusta y la opción de fijarlo a mano. */
export function HardwareCard() {
  const status = useApi<HardwareStatus>('/api/hardware')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const data = status.data

  const choose = async (choice: HardwareChoice) => {
    setSaving(true)
    setError(null)
    try {
      await put<HardwareStatus>('/api/hardware', { profile: choice })
      await status.reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  const setLimits = async (changes: Partial<HardwareLimits>) => {
    setSaving(true)
    setError(null)
    try {
      await put<HardwareStatus>('/api/hardware/limits', changes)
      await status.reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="card" data-testid="hardware-card">
      <h2>Este equipo</h2>
      {status.loading && !data && <p className="muted">Detectando el equipo…</p>}
      {status.error && <div className="banner error">No se pudo detectar el equipo: {status.error}</div>}
      {data && (
        <>
          <div className="toolbar">
            <span>
              Perfil en uso: <strong>{data.profile ? PROFILE_NAMES[data.profile] : '—'}</strong>
              {data.choice === 'auto' ? ' (automático)' : ' (elegido a mano)'}
            </span>
            <label className="select-field">
              Perfil
              <select value={data.choice} disabled={saving} onChange={(e) => void choose(e.target.value as HardwareChoice)}>
                <option value="auto">Automático (detectado: {PROFILE_NAMES[data.detected.profile]})</option>
                <option value="basico">Básico</option>
                <option value="medio">Medio</option>
                <option value="alto">Alto</option>
              </select>
            </label>
          </div>
          <p className="muted small">Por qué se detectó «{PROFILE_NAMES[data.detected.profile]}»: {data.detected.reason}.</p>
          {!data.detected.cpu_ai_available && data.detected.cpu_ai_reason && (
            <div className="banner warn">{data.detected.cpu_ai_reason}</div>
          )}
          <ul className="small">
            {tuningLines(data.tuning).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          {data.limits && data.limits_range && (
            <LimitsForm limits={data.limits} range={data.limits_range} saving={saving} onChange={setLimits} />
          )}
          {error && <div className="banner error">{error}</div>}
        </>
      )}
    </section>
  )
}
