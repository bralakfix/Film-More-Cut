import { describe, expect, it } from 'vitest'
import type { Clip } from '../../app/ui/src/api/types'
import { BLEND_CSS, blendCss } from '../../app/ui/src/render/playerMath'

describe('modos de fusión en la vista previa', () => {
  it('cada modo guardado tiene su mix-blend-mode y lo desconocido queda normal', () => {
    const clip = (blend_mode?: string) => ({ id: 'c', timeline_start: 0, duration: 1, params: blend_mode ? { blend_mode } : {} }) as Clip
    expect(blendCss(clip('add'))).toBe('plus-lighter')
    expect(blendCss(clip('burn'))).toBe('color-burn')
    expect(blendCss(clip())).toBe('')
    expect(blendCss(clip('soft-light'))).toBe('')
    // Los mismos diez modos que el motor (BLEND_MODES en timeline/model.py).
    expect(Object.keys(BLEND_CSS).sort()).toEqual(['add', 'burn', 'darken', 'difference', 'dodge', 'hardlight', 'lighten', 'multiply', 'overlay', 'screen'])
  })
})
