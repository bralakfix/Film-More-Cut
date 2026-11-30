import { describe, expect, it } from 'vitest'
import type { Job } from '../../app/ui/src/api/types'
import { ASPECTS, aspectName, fpsLabel, sizeProblem } from '../../app/ui/src/modules/home/aspect'
import {
  DEFAULT_PREFS, filterProjects, formatDuration, parsePrefs, relativeDate, sortProjects, stateLabel, type LocalProject,
} from '../../app/ui/src/modules/home/projects'
import { CATEGORIES, FEATURED, TOOLS, type Tool } from '../../app/ui/src/modules/toolbox/catalog'
import { NO_FILTER, availabilityFrom, filterTools, unmetRequirements } from '../../app/ui/src/modules/toolbox/filter'
import { jobsLostOnLeave, leaveWarning } from '../../app/ui/src/state/leaving'

const byId = (id: string) => TOOLS.find((t) => t.id === id) as Tool
// Archivos de pytest que existen de verdad (Vite resuelve el patrón; no se carga ninguno).
const PYTESTS = new Set(Object.keys(import.meta.glob('../python/test_*.py')).map((p) => p.split('/').pop()))

describe('catálogo de herramientas', () => {
  it('tiene ids únicos y categorías conocidas', () => {
    expect(new Set(TOOLS.map((t) => t.id)).size).toBe(TOOLS.length)
    const cats = new Set(CATEGORIES.map((c) => c.id))
    for (const t of TOOLS) expect(cats.has(t.category), t.id).toBe(true)
  })

  it('incluye las 24 herramientas de la referencia y destaca las 12 de los accesos rápidos', () => {
    const reference = ['smart-clips', 'scene-cut', 'enhance', 'color-palette', 'ambient-music', 'reframe', 'tracking', 'multicam',
      'portrait', 'translate', 'face-mosaic', 'object-remove', 'sticker', 'voice-clone', 'ai-music', 'ai-image', 'screen-recorder',
      'text-to-video', 'text-edit', 'silence', 'copywriting', 'instant-cutter', 'beat-sync', 'instant-mode']
    for (const id of reference) expect(byId(id), id).toBeDefined()
    expect(FEATURED.map((t) => t.id)).toEqual(reference.slice(0, 12))
  })

  it('«Funcional» solo con pruebas que existen; lo demás explica qué falta', () => {
    for (const t of TOOLS) {
      if (t.status === 'ready') {
        expect(t.tests?.length, t.id).toBeGreaterThan(0)
        expect(PYTESTS.size).toBeGreaterThan(20) // el patrón encuentra las pruebas (si no, la comprobación no valdría)
        for (const f of t.tests!) expect(PYTESTS.has(f), `${t.id}: ${f}`).toBe(true)
        expect(t.open.to, t.id).not.toBe('sheet')
      } else {
        expect(t.missing, t.id).toBeTruthy()
      }
      if (t.status === 'partial') expect(t.now, t.id).toBeTruthy()
    }
  })
})

describe('búsqueda y filtros de la caja', () => {
  const none = new Set<string>()
  it('busca sin tildes en nombre, descripción y palabras clave, y ordena alfabéticamente', () => {
    expect(filterTools(TOOLS, { ...NO_FILTER, query: 'traduccion' }, none).map((t) => t.id)).toEqual(['translate'])
    expect(filterTools(TOOLS, { ...NO_FILTER, query: 'superficies' }, none).map((t) => t.id)).toEqual(['tracking'])
    const all = filterTools(TOOLS, NO_FILTER, none).map((t) => t.name)
    expect(all).toEqual([...all].sort((a, b) => a.localeCompare(b, 'es')))
  })

  it('filtra por categoría, IA, estado y favoritas', () => {
    const audio = filterTools(TOOLS, { ...NO_FILTER, category: 'audio' }, none)
    expect(audio.length).toBeGreaterThan(0)
    expect(audio.every((t) => t.category === 'audio')).toBe(true)
    expect(filterTools(TOOLS, { ...NO_FILTER, ai: 'no-ai' }, none).every((t) => !t.ai)).toBe(true)
    expect(filterTools(TOOLS, { ...NO_FILTER, status: 'usable' }, none).every((t) => ['ready', 'partial'].includes(t.status))).toBe(true)
    expect(filterTools(TOOLS, { ...NO_FILTER, status: 'needs_model' }, none).map((t) => t.id)).toContain('portrait')
    expect(filterTools(TOOLS, { ...NO_FILTER, favorites: true }, new Set(['reframe'])).map((t) => t.id)).toEqual(['reframe'])
  })

  it('dice qué modelo falta en este equipo (lo opcional, aparte)', () => {
    const av = availabilityFrom({
      models: [
        { id: 'whisper-small', name: 'Whisper small', kind: 'asr', status: { state: 'installed' } },
        { id: 'yunet-2023mar', name: 'YuNet', kind: 'vision', status: { state: 'not_installed' } },
      ],
      llm: { ready: false },
    })
    expect(unmetRequirements(byId('reframe'), av)).toEqual([{ label: 'Modelo «YuNet»', optional: false }])
    expect(unmetRequirements(byId('smart-clips'), av)).toEqual([{ label: 'El modelo de lenguaje local', optional: true }])
    expect(unmetRequirements(byId('scene-cut'), av)).toEqual([])
    expect(unmetRequirements(byId('reframe'), null)).toEqual([]) // sin datos todavía: no se inventa nada
  })

  it('una versión anterior completa (outdated) cuenta como disponible; una dañada, no (etapa 9)', () => {
    const av = availabilityFrom({
      models: [
        { id: 'whisper-small', name: 'Whisper small', kind: 'asr', status: { state: 'outdated' } },
        { id: 'yunet-2023mar', name: 'YuNet', kind: 'vision', status: { state: 'outdated' } },
      ],
      llm: { ready: false },
    })
    expect(av.asr).toBe(true)
    expect(unmetRequirements(byId('reframe'), av)).toEqual([])
    const broken = availabilityFrom({
      models: [{ id: 'yunet-2023mar', name: 'YuNet', kind: 'vision', status: { state: 'corrupt' } }],
      llm: { ready: false },
    })
    expect(unmetRequirements(byId('reframe'), broken)).toEqual([{ label: 'Modelo «YuNet»', optional: false }])
  })
})

describe('relación de aspecto del proyecto nuevo', () => {
  it('cada tamaño propuesto es par y tiene la relación que dice', () => {
    for (const a of ASPECTS) {
      for (const [w, h] of a.sizes) {
        expect(sizeProblem(w, h), `${a.id} ${w}×${h}`).toBeNull()
        expect(aspectName(w, h), `${w}×${h}`).toBe(a.id)
      }
    }
  })

  it('nombra relaciones conocidas o reducidas y valida tamaños personalizados', () => {
    expect(aspectName(1920, 1080)).toBe('16:9')
    expect(aspectName(1000, 600)).toBe('5:3')
    expect(sizeProblem(1081, 1920)).toMatch(/pares/)
    expect(sizeProblem(8000, 1080)).toMatch(/16 a 7680/)
    expect(sizeProblem(Number.NaN, 1080)).toMatch(/enteros/)
    expect(fpsLabel({ num: 30000, den: 1001 })).toBe('29,97 fps')
  })
})

describe('proyectos locales', () => {
  const p = (over: Partial<LocalProject>): LocalProject => ({
    path: 'D:\\p\\a.vedit', name: 'A', state: 'ok', source: 'folder', is_open: false, has_thumb: false, ...over,
  })
  const list = [
    p({ name: 'Boda', path: 'D:\\p\\boda.vedit', modified_at: '2026-10-01T00:00:00Z', duration_s: 300, opened_at: '2026-10-28T00:00:00Z' }),
    p({ name: 'árbol', path: 'D:\\p\\arbol.vedit', modified_at: '2026-10-20T00:00:00Z', duration_s: 20 }),
    p({ name: 'Canal', path: 'E:\\otros\\canal.vedit', modified_at: '2026-09-01T00:00:00Z' }),
  ]
  it('busca por nombre o carpeta, sin tildes', () => {
    expect(filterProjects(list, 'ARBOL').map((x) => x.name)).toEqual(['árbol'])
    expect(filterProjects(list, 'otros').map((x) => x.name)).toEqual(['Canal'])
  })
  it('ordena por modificación, apertura, nombre y duración', () => {
    expect(sortProjects(list, 'modified').map((x) => x.name)).toEqual(['árbol', 'Boda', 'Canal'])
    expect(sortProjects(list, 'opened')[0].name).toBe('Boda')
    expect(sortProjects(list, 'name').map((x) => x.name)).toEqual(['árbol', 'Boda', 'Canal'])
    expect(sortProjects(list, 'duration').map((x) => x.name)).toEqual(['Boda', 'árbol', 'Canal'])
  })
  it('estados, textos y preferencias', () => {
    expect(stateLabel(p({ is_open: true }))?.text).toBe('Abierto')
    expect(stateLabel(p({ state: 'missing_media', missing_media: 2 }))).toEqual({ text: 'Faltan 2 medios', tone: 'warn' })
    expect(stateLabel(p({ state: 'damaged' }))?.tone).toBe('bad')
    expect(stateLabel(p({}))).toBeNull()
    expect(formatDuration(3725)).toBe('1:02:05')
    expect(relativeDate('2026-10-29T11:30:00Z', Date.parse('2026-10-29T12:00:00Z'))).toBe('hace 30 min')
    expect(parsePrefs('{"view":"list","sort":"name"}')).toEqual({ view: 'list', sort: 'name' })
    expect(parsePrefs('no es json')).toEqual(DEFAULT_PREFS)
    expect(parsePrefs('{"view":"x","sort":"y"}')).toEqual(DEFAULT_PREFS)
  })
})

describe('aviso al cerrar o cambiar de proyecto', () => {
  const job = (over: Partial<Job>): Job => ({
    id: 'j', type: 'render.export', project_id: 'p1', status: 'running', created_at: '', params: { label: 'Exportar: A' }, progress: 0.3,
    ...over,
  }) as Job
  it('solo cuenta los trabajos en curso del proyecto que se perderían', () => {
    const jobs = [
      job({ id: 'a' }),
      job({ id: 'b', type: 'media.proxy' }), // se regenera solo al reabrir
      job({ id: 'c', status: 'done' }),
      job({ id: 'd', project_id: 'p2' }),
      job({ id: 'e', type: 'asr.transcribe', status: 'queued', params: { label: 'Transcribir' } }),
    ]
    expect(jobsLostOnLeave(jobs, 'p1').map((j) => j.id)).toEqual(['a', 'e'])
    expect(jobsLostOnLeave(jobs, null)).toEqual([])
  })
  it('sin trabajos no pregunta; con ellos, los nombra', () => {
    expect(leaveWarning([])).toBeNull()
    const text = leaveWarning([job({})])!
    expect(text).toContain('Hay un trabajo en curso')
    expect(text).toContain('• Exportar: A')
    expect(text).toContain('ya están guardados')
  })
})
