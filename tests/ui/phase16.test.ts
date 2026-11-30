import { describe, expect, it } from 'vitest'
import { formatCacheBytes } from '../../app/ui/src/modules/settings/SystemPanel'

describe('Fase 16: formato de caché y diagnóstico de recursos', () => {
  it('formatea bytes, KB, MB y GB con coma decimal en español', () => {
    expect(formatCacheBytes(0)).toBe('0 B')
    expect(formatCacheBytes(512)).toBe('512 B')
    expect(formatCacheBytes(2048)).toBe('2,0 KB')
    expect(formatCacheBytes(5 * 1024 * 1024)).toBe('5,0 MB')
    expect(formatCacheBytes(1.5 * 1024 * 1024 * 1024)).toBe('1,50 GB')
  })
})
