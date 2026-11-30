import { describe, expect, it } from 'vitest'
import { level, meterItems, type UsageSample } from '../../app/ui/src/shared/ResourceMeter'

const full: UsageSample = {
  ready: true,
  cpu: { percent: 37.4, threads: 12 },
  ram: { percent: 71.2, used_gb: 11.4, total_gb: 16 },
  vram: { percent: 93.8, used_mb: 7680, total_mb: 8192, name: 'GTX 1080' },
  disk: { percent: 55.5, free_gb: 410.2, total_gb: 931.5, path: 'D:\\' },
  at: 1,
}

describe('indicador de recursos', () => {
  it('muestra los cuatro recursos en orden con su porcentaje redondeado', () => {
    const items = meterItems(full)
    expect(items.map((i) => i.label)).toEqual(['CPU', 'RAM', 'VRAM', 'Disco'])
    expect(items.map((i) => i.value)).toEqual(['37 %', '71 %', '94 %', '56 %'])
    expect(items[2].title).toContain('7680 de 8192 MB')
    expect(items[3].title).toContain('410.2 GB libres')
  })

  it('sin GPU NVIDIA la VRAM es «—», no 0 %, y lo explica', () => {
    const vram = meterItems({ ...full, vram: null })[2]
    expect(vram.value).toBe('—')
    expect(vram.percent).toBeNull()
    expect(vram.title).toContain('no hay GPU NVIDIA')
  })

  it('antes de la primera muestra todo es «—»', () => {
    expect(meterItems(null).map((i) => i.value)).toEqual(['—', '—', '—', '—'])
    expect(meterItems(null)[2].title).toContain('sin dato todavía')
  })

  it('niveles de color: normal, aviso desde 70 % y alto desde 90 %', () => {
    expect(level(10)).toBe('ok')
    expect(level(69.9)).toBe('ok')
    expect(level(70)).toBe('warn')
    expect(level(90)).toBe('high')
  })
})
