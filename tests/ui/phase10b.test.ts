import { describe, expect, it } from 'vitest'
import type { Clip } from '../../app/ui/src/api/types'
import { companionIds, groupIds } from '../../app/ui/src/modules/timeline/math'

// Fase 10b: lo que se mueve, copia o elimina con un clip debe ser lo mismo que hace el motor (`_with_companions`).

const c = (id: string, extra: Partial<Clip> = {}): Clip =>
  ({ id, media_id: 'm', source_in: 0, timeline_start: 0, duration: 1, params: {}, ...extra }) as unknown as Clip

describe('grupos y vínculos', () => {
  const clips = [
    c('v1', { group: 'g', link: 'l1' }),
    c('a1', { link: 'l1' }), // audio separado de v1
    c('t1', { group: 'g' }),
    c('t2', { group: 'g2' }),
    c('suelto'),
  ]

  it('sigue grupos y vínculos en cadena', () => {
    expect(companionIds(clips, ['t1']).sort()).toEqual(['a1', 't1', 'v1'])
    expect(companionIds(clips, ['a1']).sort()).toEqual(['a1', 't1', 'v1'])
    expect(companionIds(clips, ['suelto'])).toEqual(['suelto'])
    expect(companionIds(clips, ['t2', 'suelto']).sort()).toEqual(['suelto', 't2'])
  })

  it('selecciona el grupo entero de un clip', () => {
    expect(groupIds(clips, clips[2]).sort()).toEqual(['t1', 'v1'])
    expect(groupIds(clips, clips[4])).toEqual(['suelto'])
  })
})
