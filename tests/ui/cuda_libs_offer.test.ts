import { describe, expect, it } from 'vitest'
import { offerCudaLibs, uninstallQuestion } from '../../app/ui/src/modules/models/ModelsPanel'

const gpu = { name: 'GTX 1080', vram_total_mb: 8192, vram_free_mb: 7000 }

describe('Bibliotecas de NVIDIA (ADR-0017)', () => {
  it('se ofrecen solo con una GPU NVIDIA y sin las bibliotecas', () => {
    expect(offerCudaLibs({ gpu, cuda_libs: false })).toBe(true)
    expect(offerCudaLibs({ gpu, cuda_libs: true })).toBe(false)
    expect(offerCudaLibs({ gpu: null, cuda_libs: false })).toBe(false)
  })
})

describe('Desinstalar (etapa 9)', () => {
  const base = { name: 'Qwen3 8B', download_bytes: 5_027_783_488, source: { type: 'huggingface' as const, revision: 'b'.repeat(40) } }

  it('al día: se puede volver a descargar', () => {
    const q = uninstallQuestion({ ...base, status: { state: 'installed', installed_bytes: 5_027_783_488 } })
    expect(q).toContain('se puede volver a descargar')
  })

  it('versión anterior: no promete recuperar esa versión, solo la del catálogo', () => {
    const q = uninstallQuestion({ ...base, status: { state: 'outdated', installed_bytes: 4 * 2 ** 30, installed_revision: 'a'.repeat(40) } })
    expect(q).not.toContain('se puede volver a descargar')
    expect(q).toContain('(aaaaaaaa) ya no está en el catálogo y no se podrá volver a descargar')
    expect(q).toContain('versión actual (bbbbbbbb, 5,03 GB)')
    expect(q).toContain('Libera 4.00 GB')
  })
})
