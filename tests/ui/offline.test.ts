import { afterEach, describe, expect, it, vi } from 'vitest'
import indexHtml from '../../app/ui/index.html?raw'

// La vista previa de subtítulos (jassub) puede descargar tipografías de fonts.googleapis.com si no se desactiva.
// Ver docs/AUDITORIA_DEPENDENCIAS.md: el editor funciona sin Internet y esto lo protege.
const created = vi.hoisted(() => [] as Record<string, unknown>[])
// `ready` de cada jassub simulado (por defecto, listo al momento) y los dibujos que se le piden.
const fake = vi.hoisted(() => ({ ready: () => Promise.resolve(), renders: [] as number[] }))

vi.mock('jassub', () => ({
  default: class {
    ready = fake.ready()
    busy = false
    renderer = { setTrack: async () => undefined, addFonts: async () => undefined }
    constructor(opts: Record<string, unknown>) {
      created.push(opts)
    }
    manualRender = async (data: { mediaTime: number }) => {
      fake.renders.push(data.mediaTime)
    }
    destroy = async () => undefined
  },
}))
vi.mock('jassub/dist/wasm/jassub-worker-modern.wasm?url', () => ({ default: 'modern.wasm' }))
vi.mock('jassub/dist/wasm/jassub-worker.wasm?url', () => ({ default: 'worker.wasm' }))
vi.mock('../../app/ui/src/render/subtitleWorker?worker&url', () => ({ default: 'worker.js' }))

const { SubtitleOverlay } = await import('../../app/ui/src/render/subtitleOverlay')

function fakeHost() {
  const canvas = { style: {} as Record<string, string>, remove: () => undefined }
  vi.stubGlobal('document', { createElement: () => canvas })
  vi.stubGlobal('performance', { now: () => 0 })
  return { appendChild: () => undefined } as unknown as HTMLElement
}

afterEach(() => {
  created.length = 0
  fake.renders.length = 0
  fake.ready = () => Promise.resolve()
  vi.unstubAllGlobals()
})

describe('vista previa de subtítulos', () => {
  it('no dibuja hasta que libass está listo (antes fallaba con «_resizeCanvas»)', async () => {
    let open!: () => void
    fake.ready = () => new Promise<void>((resolve) => (open = resolve))
    const overlay = new SubtitleOverlay(fakeHost())
    const content = overlay.setContent(null, 1920, 1080)
    await overlay.render(1)
    expect(fake.renders).toEqual([])
    open()
    await content
    await overlay.render(2)
    expect(fake.renders.at(-1)).toBe(2)
  })
})

describe('sin consultas a Internet', () => {
  it('la vista previa de subtítulos crea jassub con queryFonts: false', async () => {
    const overlay = new SubtitleOverlay(fakeHost())
    await overlay.setContent(null, 1920, 1080)
    expect(created).toHaveLength(1)
    expect(created[0].queryFonts).toBe(false)
    expect(overlay.error).toBeNull()
  })

  it('jassub se crea una sola vez aunque se pidan fuentes y contenido a la vez', async () => {
    const overlay = new SubtitleOverlay(fakeHost())
    await Promise.all([overlay.setContent(null, 1280, 720), overlay.setFonts([], 'Arial')])
    expect(created).toHaveLength(1)
    expect(created[0].queryFonts).toBe(false)
  })

  it('la política de seguridad de la interfaz solo permite conexiones locales', () => {
    const csp = /Content-Security-Policy"\s+content="([^"]+)"/.exec(indexHtml)?.[1]
    expect(csp).toBeDefined()
    const directives = new Map(
      csp!.split(';').map((d) => d.trim().split(/\s+/)).filter((p) => p[0]).map(([name, ...src]) => [name, src]),
    )
    for (const name of ['default-src', 'connect-src', 'font-src', 'script-src', 'media-src', 'img-src']) {
      const sources = directives.get(name) ?? []
      // Cualquier origen remoto (https://…, http://otro-host, comodines) rompería el funcionamiento sin Internet.
      const remote = sources.filter((s) => /^(https?|wss?):/.test(s) && !/^(https?|wss?):\/\/127\.0\.0\.1(:\*|:\d+)?$/.test(s))
      expect(remote, name).toEqual([])
      expect(sources, name).not.toContain('*')
    }
    expect(directives.get('connect-src')).toBeDefined()
  })
})
