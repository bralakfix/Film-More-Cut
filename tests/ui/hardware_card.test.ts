import { describe, expect, it } from 'vitest'
import { tuningLines } from '../../app/ui/src/modules/settings/HardwareCard'

describe('Este equipo (ADR-0017)', () => {
  it('explica lo que cambia en un equipo básico', () => {
    const lines = tuningLines({ heavy_jobs: 1, proxy_height: 360, light_ai: true })
    expect(lines[0]).toMatch(/^Una tarea pesada a la vez/)
    expect(lines[1]).toContain('360p')
    expect(lines[1]).toContain('se rehacen')
    expect(lines[2]).toContain('Whisper small')
  })

  it('en medio y alto deja los valores de siempre', () => {
    const lines = tuningLines({ heavy_jobs: 2, proxy_height: 540, light_ai: false })
    expect(lines).toEqual([
      'Hasta 2 tareas pesadas a la vez.',
      'Proxys de edición de 540p.',
      'Modelos de IA por defecto según la GPU: con NVIDIA, los más capaces.',
    ])
  })
})
