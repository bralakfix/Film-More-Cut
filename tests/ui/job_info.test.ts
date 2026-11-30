import { describe, expect, it } from 'vitest'
import type { Job } from '../../app/ui/src/api/types'
import {
  allSettledOk, blockersOf, detailLines, elapsedSeconds, formatDuration, isLongJob, jobReport, labelOf, newLongJobs,
  resourcesLabel, retryBlock, retryHint, statusLine,
} from '../../app/ui/src/modules/jobs/jobInfo'

const job = (over: Partial<Job>): Job => ({ id: 'x', type: 'render.export', status: 'queued', created_at: '', params: {}, progress: 0, ...over })

describe('estado legible de un trabajo', () => {
  it('uno en cola dice a qué trabajo en marcha espera', () => {
    const diar = job({ id: 'd', type: 'diarization.run', status: 'running', progress: 0.64, params: { label: 'Separar hablantes' } })
    const prev = job({ id: 'p', params: { label: 'Exportar: prueba (vista previa de comentarios)' } })
    expect(blockersOf(prev, [diar, prev]).map((j) => j.id)).toEqual(['d'])
    expect(statusLine(prev, [diar, prev])).toBe('En cola: espera a «Separar hablantes» (64 %)')
  })

  it('sin nada en marcha, en cola empieza enseguida; en marcha muestra mensaje y porcentaje', () => {
    expect(statusLine(job({}), [])).toBe('En cola: empieza en un momento')
    expect(statusLine(job({ status: 'running', progress: 0.4, message: 'Exportando…' }), [])).toBe('Exportando… · 40 %')
    expect(statusLine(job({ status: 'running', progress: 0.4, message: 'Completado' }), [])).toBe('En marcha · 40 %')
  })

  it('un fallo enseña el mensaje para el usuario', () => {
    expect(statusLine(job({ status: 'failed', error: { code: 'e', user_message: 'Sin espacio' } }), [])).toBe('Sin espacio')
    expect(labelOf(job({ type: 'media.thumbs', params: { path: 'D:/videos/a.mp4' } }))).toBe('Miniaturas: a.mp4')
  })
})

// ---- Seguimiento y reintento (etapa 1 del plan A–H) ----------------------------------------------------------------
const T0 = Date.parse('2026-11-10T10:00:00Z')
const iso = (ms: number) => new Date(ms).toISOString()

describe('tiempo transcurrido', () => {
  it('se cuenta desde que empezó hasta ahora o hasta que terminó', () => {
    expect(elapsedSeconds(job({ status: 'queued' }), T0)).toBeNull()
    expect(elapsedSeconds(job({ status: 'running', started_at: iso(T0) }), T0 + 65_000)).toBe(65)
    expect(elapsedSeconds(job({ status: 'done', started_at: iso(T0), finished_at: iso(T0 + 3_000) }), T0 + 999_000)).toBe(3)
    expect(elapsedSeconds(job({ status: 'running', started_at: 'basura' }), T0)).toBeNull()
  })

  it('se escribe en segundos, minutos u horas', () => {
    expect(formatDuration(0)).toBe('0 s')
    expect(formatDuration(45.4)).toBe('45 s')
    expect(formatDuration(65)).toBe('1 min 05 s')
    expect(formatDuration(3725)).toBe('1 h 02 min')
    expect(formatDuration(-3)).toBe('0 s')
  })
})

describe('recursos', () => {
  it('se muestran con nombres legibles y la cantidad si es más de uno', () => {
    expect(resourcesLabel({ gpu: 1 })).toBe('GPU')
    expect(resourcesLabel({ cpu_heavy: 2 })).toBe('CPU pesada ×2')
    expect(resourcesLabel({ cpu_heavy: 1, gpu: 1 })).toBe('CPU pesada · GPU')
    expect(resourcesLabel({ disk_io: 1, gpu_vram_mb: 900 })).toBe('Disco')
    expect(resourcesLabel(undefined)).toBe('')
    expect(resourcesLabel({})).toBe('')
  })
})

describe('apertura automática de la ventana de Tareas', () => {
  const since = T0
  it('solo con tareas largas nuevas, en cola o en marcha, creadas desde que se abrió el editor', () => {
    const list = [
      job({ id: 'export', status: 'queued', created_at: iso(T0 + 1000) }),
      job({ id: 'thumbs', type: 'media.thumbs', status: 'queued', created_at: iso(T0 + 1000) }),
      job({ id: 'preview', type: 'render.preview', status: 'running', created_at: iso(T0 + 1000) }),
      job({ id: 'old', status: 'running', created_at: iso(T0 - 60_000) }),
      job({ id: 'finished', status: 'done', created_at: iso(T0 + 1000) }),
      job({ id: 'asr', type: 'asr.transcribe', status: 'running', created_at: iso(T0 - 1000) }), // margen de reloj
    ]
    expect(newLongJobs(list, since, new Set()).map((j) => j.id)).toEqual(['export', 'asr'])
    expect(newLongJobs(list, since, new Set(['export', 'asr']))).toEqual([])
  })

  it('las automáticas y las cortas no cuentan como largas', () => {
    for (const type of ['media.thumbs', 'media.waveform', 'media.proxy', 'render.preview', 'render.estimate']) {
      expect(isLongJob(job({ type }))).toBe(false)
    }
    for (const type of ['render.export', 'asr.transcribe', 'diarization.run', 'highlights.find', 'models.download']) {
      expect(isLongJob(job({ type }))).toBe(true)
    }
  })

  it('se pliega sola solo si todo lo seguido terminó sin fallar', () => {
    const ids = new Set(['a', 'b'])
    expect(allSettledOk([job({ id: 'a', status: 'done' }), job({ id: 'b', status: 'cancelled' })], ids)).toBe(true)
    expect(allSettledOk([job({ id: 'a', status: 'done' }), job({ id: 'b', status: 'running' })], ids)).toBe(false)
    expect(allSettledOk([job({ id: 'a', status: 'done' }), job({ id: 'b', status: 'failed' })], ids)).toBe(false)
    expect(allSettledOk([job({ id: 'z', status: 'done' })], ids)).toBe(false)
  })
})

describe('reintentar', () => {
  it('solo fallidas o canceladas, de un tipo reintentable y una sola vez', () => {
    expect(retryBlock(job({ status: 'failed', retryable: true }))).toBeNull()
    expect(retryBlock(job({ status: 'cancelled', retryable: true }))).toBeNull()
    expect(retryBlock(job({ status: 'failed', retryable: false }))).toMatch(/desde su panel/)
    expect(retryBlock(job({ status: 'failed' }))).toMatch(/desde su panel/) // tareas anteriores a esta versión
    expect(retryBlock(job({ status: 'failed', retryable: true, retried_by: 'n' }))).toMatch(/Ya se reintentó/)
    expect(retryBlock(job({ status: 'done', retryable: true }))).not.toBeNull()
    expect(retryBlock(job({ status: 'running', retryable: true }))).not.toBeNull()
  })

  it('la exportación avisa de que repite el montaje tal como estaba al pedirla', () => {
    expect(retryHint(job({ type: 'render.export' }))).toMatch(/tal como estaba al pedirlo/)
    expect(retryHint(job({ type: 'render.export' }))).toMatch(/nunca sobrescribe/)
    expect(retryHint(job({ type: 'asr.transcribe' }))).toMatch(/mismas opciones/)
  })
})

describe('detalles', () => {
  it('incluyen fechas, duración, recursos, error y enlaces, pero no los parámetros', () => {
    const failed = job({
      id: 'abc', status: 'failed', created_at: iso(T0), started_at: iso(T0), finished_at: iso(T0 + 90_000),
      resources: { cpu_heavy: 2 }, retry_of: 'old1', params: { label: 'Exportar: prueba', document: { secreto: 1 } },
      error: { code: 'ffmpeg.failed', user_message: 'FFmpeg falló', detail: 'código 1' },
    })
    const lines = Object.fromEntries(detailLines(failed, T0))
    expect(lines['Tarea']).toBe('Exportar: prueba')
    expect(lines['Duración']).toBe('1 min 30 s')
    expect(lines['Recursos']).toBe('CPU pesada ×2')
    expect(lines['Error']).toBe('FFmpeg falló (ffmpeg.failed)')
    expect(lines['Detalle técnico']).toBe('código 1')
    expect(lines['Reintento de']).toBe('old1')
    const report = jobReport(failed, T0)
    expect(report).toContain('Identificador: abc')
    expect(report).not.toContain('secreto')
  })
})
