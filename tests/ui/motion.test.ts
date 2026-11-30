import { afterEach, describe, expect, it, vi } from 'vitest'
import { isMotionEnabled, prefersReducedMotion, setMotion } from '../../app/ui/src/shared/motion'

async function loadMotionCss(): Promise<string> {
  const fsMod = 'node:fs'
  const urlMod = 'node:url'
  const { readFileSync } = await import(/* @vite-ignore */ fsMod)
  const { fileURLToPath } = await import(/* @vite-ignore */ urlMod)
  const cssPath = fileURLToPath(new URL('../../app/ui/src/motion.css', import.meta.url))
  return readFileSync(cssPath, 'utf8')
}

describe('Control de animaciones de la interfaz (A13)', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('prefersReducedMotion consulta matchMedia cuando existe window', () => {
    vi.stubGlobal('window', {
      matchMedia: vi.fn((q: string) => ({ matches: q === '(prefers-reduced-motion: reduce)' })),
    })
    expect(prefersReducedMotion()).toBe(true)

    vi.stubGlobal('window', {
      matchMedia: vi.fn(() => ({ matches: false })),
    })
    expect(prefersReducedMotion()).toBe(false)
  })

  it('prefersReducedMotion devuelve false sin entorno DOM', () => {
    vi.stubGlobal('window', undefined)
    expect(prefersReducedMotion()).toBe(false)
  })

  it('setMotion alterna la clase body.no-motion y se refleja en isMotionEnabled', () => {
    const classes = new Set<string>()
    const body = {
      classList: {
        toggle: (name: string, force?: boolean) => {
          const add = force ?? !classes.has(name)
          if (add) classes.add(name)
          else classes.delete(name)
          return add
        },
        contains: (name: string) => classes.has(name),
      },
    }
    vi.stubGlobal('document', { body })
    vi.stubGlobal('window', { matchMedia: vi.fn(() => ({ matches: false })) })

    expect(isMotionEnabled()).toBe(true)
    setMotion(false)
    expect(classes.has('no-motion')).toBe(true)
    expect(isMotionEnabled()).toBe(false)

    setMotion(true)
    expect(classes.has('no-motion')).toBe(false)
    expect(isMotionEnabled()).toBe(true)
  })

  it('isMotionEnabled devuelve false cuando el sistema prefiere movimiento reducido', () => {
    vi.stubGlobal('document', { body: { classList: { contains: () => false } } })
    vi.stubGlobal('window', { matchMedia: vi.fn(() => ({ matches: true })) })
    expect(isMotionEnabled()).toBe(false)
  })
})

describe('Reglas CSS de motion.css (A13)', () => {
  it('todas las duraciones declaradas son <= 200 ms', async () => {
    const motionCss = await loadMotionCss()
    const stripped = motionCss.replace(/\/\*[\s\S]*?\*\//g, '')
    const matches = [...stripped.matchAll(/(\d+(?:\.\d+)?)\s*(ms|s)\b/g)]
    expect(matches.length).toBeGreaterThan(0)
    for (const [, rawNum, unit] of matches) {
      const valueMs = unit === 's' ? Number(rawNum) * 1000 : Number(rawNum)
      expect(valueMs, `Duración excesiva: ${rawNum}${unit}`).toBeLessThanOrEqual(200)
    }
  })

  it('solo anima transform y opacity (no width, height, top, left, right, bottom, margin ni padding)', async () => {
    const motionCss = await loadMotionCss()
    const stripped = motionCss.replace(/\/\*[\s\S]*?\*\//g, '')
    const forbidden = /\b(width|height|top|left|right|bottom|margin|padding)\b/i

    for (const m of stripped.matchAll(/transition\s*:\s*([^;]+);/gi)) {
      expect(m[1], `transition prohibida: ${m[1]}`).not.toMatch(forbidden)
    }

    for (const m of stripped.matchAll(/@keyframes\s+[\w-]+\s*\{([\s\S]*?\})\s*\}/gi)) {
      const body = m[1]
      expect(body, `@keyframes con propiedad prohibida: ${m[0]}`).not.toMatch(forbidden)
      const props = [...body.matchAll(/([a-z-]+)\s*:/gi)].map((p) => p[1].toLowerCase())
      for (const prop of props) {
        expect(['transform', 'opacity']).toContain(prop)
      }
    }
  })

  it('desactiva animaciones y transiciones con prefers-reduced-motion y body.no-motion', async () => {
    const motionCss = await loadMotionCss()
    expect(motionCss).toMatch(/@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)/)
    expect(motionCss).toMatch(/body\.no-motion/)
    expect(motionCss).toMatch(/animation\s*:\s*none\s*!important/)
    expect(motionCss).toMatch(/transition\s*:\s*none\s*!important/)
  })
})
