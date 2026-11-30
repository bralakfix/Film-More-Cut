// Prueba de instalación: usa el servicio local de verdad (el mismo que la app) para comprobar que lo instalado funciona:
// el servicio arranca, la interfaz se sirve, FFmpeg exporta un video, el renderizador de gráficos (Electron) dibuja un título
// y las herramientas de la Fase 10 (escenas, estabilizar, invertir, WebM y MP3) funcionan con el FFmpeg instalado.
// Escribe un informe JSON y devuelve 0 si todo salió bien.
import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, statSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { startBackend, type Backend } from './backend'

interface Step {
  name: string
  ok: boolean
  detail?: unknown
  seconds: number
}

const FLICKS = 705_600_000

export async function runSelftest(root: string, reportPath: string): Promise<number> {
  const steps: Step[] = []
  let backend = null as Backend | null
  const started = Date.now()

  const call = async <T,>(method: string, url: string, body?: unknown): Promise<T> => {
    const res = await fetch(backend!.apiBase + url, {
      method,
      headers: { 'X-Vedit-Token': backend!.token, ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    const text = await res.text()
    if (!res.ok) throw new Error(`${method} ${url}: ${res.status} ${text.slice(0, 300)}`)
    return (text.startsWith('{') || text.startsWith('[') ? JSON.parse(text) : text) as T
  }

  const step = async (name: string, fn: () => Promise<unknown>): Promise<boolean> => {
    const t0 = Date.now()
    try {
      const detail = await fn()
      steps.push({ name, ok: true, detail, seconds: (Date.now() - t0) / 1000 })
      return true
    } catch (e) {
      steps.push({ name, ok: false, detail: e instanceof Error ? e.message : String(e), seconds: (Date.now() - t0) / 1000 })
      return false
    }
  }

  const waitJob = async (id: string, timeoutMs = 240_000): Promise<Record<string, any>> => {
    const deadline = Date.now() + timeoutMs
    while (Date.now() < deadline) {
      const { jobs } = await call<{ jobs: Record<string, any>[] }>('GET', '/api/jobs')
      const job = jobs.find((j) => j.id === id)
      if (job && ['done', 'failed', 'cancelled'].includes(job.status)) return job
      await new Promise((r) => setTimeout(r, 300))
    }
    throw new Error('El trabajo no terminó a tiempo')
  }

  try {
    let ok = await step('El servicio local arranca', async () => {
      backend = await startBackend(root)
      return call('GET', '/api/health')
    })
    if (ok) {
      ok = await step('La interfaz se sirve', async () => {
        const html = await call<string>('GET', '/')
        if (!html.includes('id="root"')) throw new Error('La página no contiene la interfaz')
        return `${html.length} bytes`
      })
      ok = (await step('Capacidades reales (FFmpeg, codificadores, GPU)', async () => {
        const caps = await call<{ capabilities: { id: string; status: string }[] }>('GET', '/api/capabilities')
        const by = Object.fromEntries(caps.capabilities.map((c) => [c.id, c.status]))
        if (by['ffmpeg'] !== 'available') throw new Error(`FFmpeg: ${by['ffmpeg']}`)
        return by
      })) && ok
    }
    if (ok) {
      const temp = path.join(root, 'temp')
      mkdirSync(temp, { recursive: true })
      const clip = path.join(temp, 'autoprueba.mp4')
      ok = await step('FFmpeg crea un video de prueba', async () => {
        const ffmpeg = path.join(root, 'tools', 'ffmpeg', 'bin', 'ffmpeg.exe')
        const r = spawnSync(
          ffmpeg,
          ['-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=30:d=3', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=3',
           '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', clip],
          { encoding: 'utf8', windowsHide: true },
        )
        if (r.status !== 0) throw new Error(r.stderr || `código ${r.status}`)
        return statSync(clip).size
      })
      let mediaId = ''
      if (ok) {
        ok = await step('Crear proyecto, importar y montar', async () => {
          await call('POST', '/api/projects', { name: 'Autoprueba' })
          const imp = await call<{ imported: { id: string }[]; errors: unknown[] }>('POST', '/api/project/media/import', { paths: [clip] })
          if (!imp.imported.length) throw new Error(`No se importó: ${JSON.stringify(imp.errors)}`)
          mediaId = imp.imported[0].id
          await call('POST', '/api/project/edit', { op: 'clip.add', media_id: mediaId, start: 0, duration: 3 * FLICKS })
          return 'ok'
        })
      }
      if (ok) {
        ok = await step('Exportar un video (FFmpeg)', async () => {
          const job = await call<{ id: string }>('POST', '/api/project/export', { profile_id: 'review-540p', name: 'autoprueba' })
          const done = await waitJob(job.id)
          if (done.status !== 'done' || !done.result?.ok) throw new Error(JSON.stringify(done.error ?? done.result?.problems))
          if (!existsSync(done.result.path)) throw new Error('El archivo exportado no existe')
          return { path: done.result.path, size_bytes: done.result.size_bytes, duration_s: done.result.duration_s }
        })
      }
      if (ok) {
        ok = await step('Seguimiento de movimiento (OpenCV)', async () => {
          const doc = await call<{ document: { timeline: { tracks: { clips: { id: string }[] }[] } } }>('GET', '/api/project')
          const clipId = doc.document.timeline.tracks.flatMap((t) => t.clips)[0].id
          const job = await call<{ id: string }>('POST', '/api/vision/track', {
            clip_id: clipId, box: { x: 0.3, y: 0.3, w: 0.3, h: 0.3 }, time: 0,
          })
          const done = await waitJob(job.id)
          if (done.status !== 'done' || !done.result?.track_id) throw new Error(JSON.stringify(done.error ?? done.result))
          return { frames: done.result.frames }
        })
      }
      if (ok) {
        ok = await step('Exportar con un gráfico (renderizador de Electron)', async () => {
          await call('POST', '/api/project/edit', {
            op: 'graphic.add', template: { id: 'builtin.graphics.title', params: { text: 'Instalación' } }, start: 0, duration: 2 * FLICKS,
          })
          const job = await call<{ id: string }>('POST', '/api/project/export', { profile_id: 'review-540p', name: 'autoprueba-grafico' })
          const done = await waitJob(job.id)
          if (done.status !== 'done' || !done.result?.ok) throw new Error(JSON.stringify(done.error ?? done.result?.problems))
          return { size_bytes: done.result.size_bytes }
        })
      }
      if (ok) {
        // Fase 10: filtros de FFmpeg que no usan las exportaciones normales (vidstab, scdet, reverse, VP9/Opus, MP3).
        ok = await step('Escenas, estabilizar, invertir y exportar en WebM y MP3', async () => {
          const doc = await call<{ document: { timeline: { tracks: { clips: { id: string; media_id?: string }[] }[] } } }>('GET', '/api/project')
          const clipId = doc.document.timeline.tracks.flatMap((t) => t.clips).find((c) => c.media_id === mediaId)!.id
          const run = async (url: string, body?: unknown) => {
            const res = await call<{ id?: string; job?: { id: string } }>('POST', url, body)
            const done = await waitJob((res.job ?? res).id!)
            if (done.status !== 'done') throw new Error(`${url}: ${JSON.stringify(done.error)}`)
            return done.result ?? {}
          }
          const scenes = await run(`/api/project/clips/${clipId}/scenes`, { threshold: 10 })
          await run(`/api/project/clips/${clipId}/stabilize`, { smoothing: 15 })
          const webm = await run('/api/project/export', { profile_id: 'review-540p', name: 'autoprueba-webm', container: 'webm' })
          if (!webm.ok || webm.video?.codec !== 'vp9') throw new Error(`WebM: ${JSON.stringify(webm.problems ?? webm.video)}`)
          await call('POST', '/api/project/edit', { op: 'clip.stabilize', clip_id: clipId, remove: true })
          const reversed = await run(`/api/project/clips/${clipId}/reverse`)
          if (!reversed.applied) throw new Error(`Invertir: ${JSON.stringify(reversed)}`)
          const mp3 = await run('/api/project/export', { profile_id: 'review-540p', name: 'autoprueba-audio', container: 'mp3' })
          if (!mp3.ok || mp3.video || mp3.audio?.codec !== 'mp3') throw new Error(`MP3: ${JSON.stringify(mp3.problems ?? mp3.audio)}`)
          return { scene_cuts: scenes.cuts?.length ?? 0, webm_bytes: webm.size_bytes, mp3_bytes: mp3.size_bytes }
        })
      }
      if (ok) {
        // Fase 10b: grupos, efecto nuevo (plugin), color automático, fotograma y un lote con capítulos.
        ok = await step('Grupo, grano, color automático, fotograma y lote con capítulos', async () => {
          const doc = await call<{ document: { timeline: { tracks: { clips: { id: string; media_id?: string; scene?: unknown }[] }[] } } }>('GET', '/api/project')
          const clips = doc.document.timeline.tracks.flatMap((t) => t.clips)
          const video = clips.find((c) => c.media_id)!.id
          const graphic = clips.find((c) => c.scene)!.id
          await call('POST', '/api/project/edit', { op: 'clip.group', clip_ids: [video, graphic] })
          await call('POST', '/api/project/edit', { op: 'clip.update', clip_ids: [video], params: { effects: [{ plugin: 'builtin.effect.film-grain' }] } })
          await call('POST', '/api/color/auto', { clip_ids: [video] })
          await call('POST', '/api/project/edit', { op: 'marker.add', time: FLICKS, name: 'Segunda parte' })
          const frame = await call<{ path: string; size_bytes: number }>('POST', '/api/project/frame', { time: FLICKS })
          if (!existsSync(frame.path) || frame.size_bytes < 100) throw new Error('No se guardó el fotograma')
          const batch = await call<{ jobs: { id: string }[] }>('POST', '/api/project/export/batch', {
            items: [
              { profile_id: 'review-540p', name: 'autoprueba-lote', container: 'mp4', chapters: true },
              { profile_id: 'review-540p', name: 'autoprueba-lote', container: 'wav' },
            ],
          })
          const results = []
          for (const j of batch.jobs) {
            const done = await waitJob(j.id)
            if (done.status !== 'done' || !done.result?.ok) throw new Error(JSON.stringify(done.error ?? done.result?.problems))
            results.push(done.result.path)
          }
          const ffprobe = path.join(root, 'tools', 'ffmpeg', 'bin', 'ffprobe.exe')
          const probe = spawnSync(ffprobe, ['-v', 'error', '-show_chapters', '-of', 'json', results[0]], { encoding: 'utf8', windowsHide: true })
          const chapters = (JSON.parse(probe.stdout || '{}').chapters ?? []).map((c: { tags?: { title?: string } }) => c.tags?.title)
          if (chapters.join('|') !== 'Inicio|Segunda parte') throw new Error(`Capítulos: ${JSON.stringify(chapters)}`)
          return { frame_bytes: frame.size_bytes, exports: results.map((p) => path.basename(p)), chapters }
        })
      }
      if (ok) {
        // 0.15.0: comentarios editables y movibles (franja de la línea de tiempo) y el trabajador de subtítulos que no
        // tapa el vídeo (lienzos sin `desynchronized`) incluido en la interfaz instalada.
        ok = await step('Comentario editado y movido; trabajador de subtítulos de la interfaz', async () => {
          const added = await call<{ comment_id: string }>('POST', '/api/project/comments', { text: 'Corta aquí', type: 'cut', time: FLICKS })
          const moved = await call<{ comments: { id: string; time: number; text: string }[] }>(
            'PATCH', `/api/project/comments/${added.comment_id}`, { time: 2 * FLICKS, text: 'Corta justo aquí' },
          )
          const c = moved.comments.find((x) => x.id === added.comment_id)
          if (!c || c.time !== 2 * FLICKS || c.text !== 'Corta justo aquí') throw new Error(`Comentario: ${JSON.stringify(c)}`)
          await call('DELETE', `/api/project/comments/${added.comment_id}`)
          const html = await call<string>('GET', '/')
          const entry = /src="\/?(assets\/index-[^"]+\.js)"/.exec(html)?.[1]
          if (!entry) throw new Error('No se encontró el script de la interfaz')
          const js = await call<string>('GET', `/${entry}`)
          if (!/assets\/subtitleWorker-[\w-]+\.js/.test(js)) throw new Error('La interfaz no incluye el trabajador de subtítulos')
          return { comment_time: c.time, entry }
        })
      }
      if (ok) {
        ok = await step('Registro de fallos y prueba de diagnóstico', async () => {
          // Se guarda un fallo de prueba, se lee de vuelta y se ejecuta la prueba de diagnóstico completa.
          const saved = await call<{ id: string; recorded: boolean }>('POST', '/api/diagnostics/failure', {
            source: 'ui', message: 'Fallo de prueba de la autoprueba', code: 'selftest.marker',
          })
          if (!saved.recorded) throw new Error('El fallo no se guardó')
          const list = await call<{ failures: { id: string }[] }>('GET', '/api/diagnostics/failures?limit=20')
          if (!list.failures.some((f) => f.id === saved.id)) throw new Error('El fallo guardado no aparece en el registro')
          const test = await call<{ status: string; checks: { id: string; status: string; detail: string }[] }>('POST', '/api/diagnostics/selftest')
          const broken = test.checks.filter((c) => c.status === 'fallo')
          if (broken.length > 0) throw new Error(broken.map((c) => `${c.id}: ${c.detail}`).join('; '))
          // Solo se quita la entrada de prueba: en una carpeta con datos del usuario, su registro de fallos se conserva
          // (antes se vaciaba entero, y se perdieron las trazas de un fallo real del usuario).
          const removed = await call<{ removed: boolean }>('DELETE', `/api/diagnostics/failures/${saved.id}`)
          if (!removed.removed) throw new Error('No se pudo quitar el fallo de prueba del registro')
          return { status: test.status, checks: test.checks.length }
        })
      }
    }
  } finally {
    backend?.stop()
  }
  const allOk = steps.length > 0 && steps.every((s) => s.ok)
  writeFileSync(reportPath, JSON.stringify({ ok: allOk, root, seconds: (Date.now() - started) / 1000, steps }, null, 2))
  return allOk ? 0 : 1
}
