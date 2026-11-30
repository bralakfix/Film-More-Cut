import { describe, expect, it } from 'vitest'
import { cleanColor } from '../../app/ui/src/modules/keyframes/helpers'
import { isGraded } from '../../app/ui/src/render/playerMath'
import { cleanHsl, cleanWheels, rgbToWheel, wheelGradient, wheelToRgb } from '../../app/ui/src/modules/color/wheels'

describe('ruedas de color', () => {
  it('el punto hacia un color lo añade y el brillo mueve los tres canales', () => {
    expect(wheelToRgb(0, 0.5, 0)).toEqual([0.5, -0.25, -0.25]) // hacia el rojo
    const [r, g, b] = wheelToRgb((2 * Math.PI) / 3, 0.4, 0)
    expect(g).toBeGreaterThan(0.39) // hacia el verde
    expect(r).toBeLessThan(0)
    expect(b).toBeLessThan(0)
    expect(wheelToRgb(1.2, 0, 0.3)).toEqual([0.3, 0.3, 0.3]) // en el centro: solo brillo
    expect(wheelToRgb(0, 1, 0.8)[0]).toBe(1) // se recorta a ±1
  })

  it('ida y vuelta: del punto a [r, g, b] y de vuelta al mismo punto', () => {
    for (const [angle, radius, master] of [[0.7, 0.6, 0.1], [-2.1, 0.3, -0.2], [3, 0.9, 0]]) {
      const back = rgbToWheel(wheelToRgb(angle, radius, master))
      expect(back.angle).toBeCloseTo(angle, 2)
      expect(back.radius).toBeCloseTo(radius, 2)
      expect(back.master).toBeCloseTo(master, 2)
    }
  })

  it('el fondo pone el rojo a la derecha y el verde arriba a la izquierda (como el tono)', () => {
    const g = wheelGradient()
    expect(g).toContain('hsl(0deg 75% 50%) 90deg') // derecha (90° desde arriba) = rojo
    expect(g).toContain('hsl(-240deg 75% 50%) 330deg') // arriba a la izquierda (330°) = −240° ≡ 120°, verde
  })

  it('solo se guarda lo que cambia algo', () => {
    expect(cleanWheels({ lift: [0, 0, 0], gain: [0.1, 0, 0], otra: [1, 1, 1] })).toEqual({ gain: [0.1, 0, 0] })
    expect(cleanWheels({ lift: [0, 0, 0] })).toBeUndefined()
    expect(cleanHsl({ red: [0, 0, 0], blue: [0, -20, 0], rosa: [5, 0, 0] })).toEqual({ blue: [0, -20, 0] })
    expect(cleanColor({ exposure: 0, wheels: { gamma: [0, 0, 0] }, hsl: { green: [10, 0, 0] } })).toEqual({ hsl: { green: [10, 0, 0] } })
  })

  it('la vista previa pide la tabla de color cuando hay ruedas o HSL (como el motor)', () => {
    expect(isGraded({ wheels: { gamma: [0.3, -0.15, -0.15] } })).toBe(true)
    expect(isGraded({ hsl: { blue: [0, -60, 0] } })).toBe(true)
    expect(isGraded({ wheels: { lift: [0, 0, 0] }, hsl: { red: [0, 0, 0] } })).toBe(false)
  })
})
