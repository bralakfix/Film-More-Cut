import { describe, expect, it } from 'vitest'
import { RAM_OPTIONS_MB, ramLabel, threadOptions } from '../../app/ui/src/modules/settings/HardwareCard'

describe('Reparto de recursos (etapa 13)', () => {
  it('ofrece hilos pares hasta el máximo del equipo, incluido el máximo', () => {
    expect(threadOptions(12)).toEqual([2, 4, 6, 8, 10, 12])
    expect(threadOptions(6)).toEqual([2, 4, 6])
    expect(threadOptions(5)).toEqual([2, 4, 5])
    expect(threadOptions(1)).toEqual([1])
  })

  it('la RAM libre se muestra en GB, y 0 significa no esperar', () => {
    expect(ramLabel(0)).toBe('No esperar')
    expect(ramLabel(1536)).toBe('1,5 GB')
    expect(ramLabel(4096)).toBe('4 GB')
    expect(RAM_OPTIONS_MB[0]).toBe(0)
  })
})
