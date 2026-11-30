import { describe, expect, it } from 'vitest'
import type { CaptionStyle } from '../../app/ui/src/api/types'
import { movedPosition, subtitleBox } from '../../app/ui/src/render/subtitleBox'

const style = (over: Partial<CaptionStyle> = {}): CaptionStyle =>
  ({ size: 5, uppercase: false, margin_h: 8, margin_v: 8, max_chars: 42, position: 'bottom', pos_x: 0.5, pos_y: 0.9, ...over }) as CaptionStyle

describe('recuadro del subtítulo en el visor (misma geometría que el ASS)', () => {
  it('abajo: centrado y apoyado sobre el margen vertical', () => {
    const b = subtitleBox(style(), 'Hola a todos', 1920, 1080)
    expect(b.anchorX).toBe(960)
    expect(b.anchorY).toBeCloseTo(1080 - 86.4)
    expect(b.x + b.w / 2).toBeCloseTo(960)
    expect(b.h).toBeCloseTo(54 * 1.25) // una línea: 5 % de 1080 × interlineado
  })

  it('un texto largo ocupa varias líneas y arriba se apoya en el margen superior', () => {
    const b = subtitleBox(style({ position: 'top' }), 'x'.repeat(100), 1920, 1080)
    expect(b.h).toBeCloseTo(3 * 54 * 1.25)
    expect(b.y).toBeCloseTo(86.4)
  })

  it('la posición libre ancla el centro inferior y arrastrar la mueve dentro del cuadro', () => {
    const b = subtitleBox(style({ position: 'custom', pos_x: 0.25, pos_y: 0.5 }), 'Hola', 1000, 1000)
    expect([b.anchorX, b.anchorY]).toEqual([250, 500])
    expect(movedPosition(b, 100, -200, 1000, 1000)).toEqual({ pos_x: 0.35, pos_y: 0.3 })
    expect(movedPosition(b, 5000, 5000, 1000, 1000)).toEqual({ pos_x: 1, pos_y: 1 })
  })
})
