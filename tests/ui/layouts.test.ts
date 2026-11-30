import { describe, expect, it } from 'vitest'
import { BUILTIN_LAYOUTS, DEFAULT_SIZES, MAX_LAYOUTS, cleanLayout, gridColumns, parseLayouts, withLayout } from '../../app/ui/src/modules/editor/layout'

const base = BUILTIN_LAYOUTS[0].layout

describe('diseños de la interfaz', () => {
  it('los de fábrica son válidos y distintos', () => {
    for (const b of BUILTIN_LAYOUTS) expect(cleanLayout(b.layout)).toEqual(b.layout) // ya están dentro de los límites
    expect(new Set(BUILTIN_LAYOUTS.map((b) => b.id)).size).toBe(BUILTIN_LAYOUTS.length)
    expect(BUILTIN_LAYOUTS.find((b) => b.id === 'color')!.layout.inspector).toBe('color')
    expect(BUILTIN_LAYOUTS.find((b) => b.id === 'viewer')!.layout).toMatchObject({ hideLeft: true, hideRight: true })
  })

  it('las columnas ocultas conservan su celda con ancho 0', () => {
    expect(gridColumns({ hideLeft: false, hideRight: false })).toBe('var(--left-w, 300px) 6px minmax(0, 1fr) 6px var(--right-w, 330px)')
    expect(gridColumns({ hideLeft: true, hideRight: true })).toBe('0 0 minmax(0, 1fr) 0 0') // siempre 5 columnas
  })

  it('guarda, sustituye por nombre y limpia lo dañado', () => {
    let list = withLayout([], ' Mi montaje ', base)
    list = withLayout(list, 'mi MONTAJE', { ...base, hideRight: true }) // mismo nombre: se sustituye
    expect(list).toHaveLength(1)
    expect(list[0]).toMatchObject({ name: 'mi MONTAJE', layout: { hideRight: true } })
    expect(() => withLayout(list, '   ', base)).toThrow('nombre')
    let full = list
    for (let i = 1; i < MAX_LAYOUTS; i++) full = withLayout(full, `D${i}`, base)
    expect(() => withLayout(full, 'Uno más', base)).toThrow(String(MAX_LAYOUTS))
    const raw = JSON.stringify([
      { name: 'Bueno', layout: { sizes: { left: 9999, right: 300, timeline: 50 }, library: 'captions', inspector: 'nada' } },
      { name: '', layout: base },
      { name: 'Roto' },
      { name: 'bueno', layout: base }, // repetido
    ])
    expect(parseLayouts(raw)).toEqual([
      { name: 'Bueno', layout: { sizes: { left: 520, right: 300, timeline: 160 }, hideLeft: false, hideRight: false, library: 'captions', inspector: null } },
    ])
    expect(parseLayouts('no es json')).toEqual([])
    expect(cleanLayout({})!.sizes).toEqual(DEFAULT_SIZES)
  })
})
