// Indicador de uso de recursos (CPU, RAM, VRAM y disco) en la barra inferior, a la izquierda.
// Lee /api/system/usage, que devuelve la última muestra tomada por el servicio en segundo plano (no lanza nvidia-smi en
// cada petición). Pregunta cada POLL_MS y se detiene mientras la ventana está oculta.

import { useEffect, useState } from 'react'
import { api } from '../api/client'

export interface UsageSample {
  ready: boolean
  cpu: { percent: number; threads: number | null } | null
  ram: { percent: number; used_gb: number; total_gb: number } | null
  vram: { percent: number; used_mb: number; total_mb: number; name: string } | null
  disk: { percent: number; free_gb: number; total_gb: number; path: string } | null
  at: number | null
}

export const POLL_MS = 3000

export type Level = 'ok' | 'warn' | 'high'

/** Nivel de color: hasta 70 % normal, hasta 90 % aviso, por encima alto. */
export function level(percent: number): Level {
  if (percent >= 90) return 'high'
  if (percent >= 70) return 'warn'
  return 'ok'
}

export interface MeterItem {
  key: 'cpu' | 'ram' | 'vram' | 'disk'
  label: string
  value: string
  percent: number | null
  title: string
}

const pct = (p: number) => `${Math.round(p)} %`

/** Lo que se muestra de cada recurso. Sin dato (sin GPU NVIDIA, o aún sin muestra) el valor es «—», nunca 0. */
export function meterItems(s: UsageSample | null): MeterItem[] {
  const cpu = s?.cpu ?? null
  const ram = s?.ram ?? null
  const vram = s?.vram ?? null
  const disk = s?.disk ?? null
  return [
    {
      key: 'cpu',
      label: 'CPU',
      value: cpu ? pct(cpu.percent) : '—',
      percent: cpu ? cpu.percent : null,
      title: cpu ? `Procesador: ${pct(cpu.percent)} de uso total${cpu.threads ? ` (${cpu.threads} hilos)` : ''}` : 'Procesador: sin dato todavía',
    },
    {
      key: 'ram',
      label: 'RAM',
      value: ram ? pct(ram.percent) : '—',
      percent: ram ? ram.percent : null,
      title: ram ? `Memoria: ${ram.used_gb} de ${ram.total_gb} GB en uso en el equipo` : 'Memoria: sin dato todavía',
    },
    {
      key: 'vram',
      label: 'VRAM',
      value: vram ? pct(vram.percent) : '—',
      percent: vram ? vram.percent : null,
      title: vram
        ? `Memoria de vídeo${vram.name ? ` (${vram.name})` : ''}: ${vram.used_mb} de ${vram.total_mb} MB en uso`
        : s?.ready
          ? 'Memoria de vídeo: no hay GPU NVIDIA o no se pudo leer'
          : 'Memoria de vídeo: sin dato todavía',
    },
    {
      key: 'disk',
      label: 'Disco',
      value: disk ? pct(disk.percent) : '—',
      percent: disk ? disk.percent : null,
      title: disk ? `Espacio en ${disk.path}: ${disk.free_gb} GB libres de ${disk.total_gb} GB (unidad de datos del editor)` : 'Disco: sin dato todavía',
    },
  ]
}

export function ResourceMeter() {
  const [sample, setSample] = useState<UsageSample | null>(null)

  useEffect(() => {
    let alive = true
    let timer: ReturnType<typeof setTimeout> | undefined
    const tick = async () => {
      if (!document.hidden) {
        try {
          const s = await api<UsageSample>('/api/system/usage')
          if (alive) setSample(s)
        } catch {
          /* el servicio se está reconectando: se mantiene la última muestra */
        }
      }
      if (alive) timer = setTimeout(tick, POLL_MS)
    }
    void tick()
    return () => {
      alive = false
      if (timer) clearTimeout(timer)
    }
  }, [])

  return (
    <div className="resource-meter" role="group" aria-label="Uso de recursos del equipo">
      {meterItems(sample).map((it) => (
        <span key={it.key} className="rm-item" data-level={it.percent === null ? 'none' : level(it.percent)} title={it.title}>
          <span className="rm-label">{it.label}</span>
          <span className="rm-bar" aria-hidden>
            <span style={{ width: `${Math.min(100, Math.max(0, it.percent ?? 0))}%` }} />
          </span>
          <span className="rm-value">{it.value}</span>
        </span>
      ))}
    </div>
  )
}
