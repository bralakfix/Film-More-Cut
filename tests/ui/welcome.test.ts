import { describe, expect, it } from 'vitest'
import { TOOLS } from '../../app/ui/src/modules/toolbox/catalog'
import { sizeLabel, STEPS, toolNeeds, type ModelInfo } from '../../app/ui/src/modules/help/welcomeSteps'

const models: ModelInfo[] = [
  { id: 'whisper-small', name: 'Whisper small', kind: 'asr', license: 'MIT', download_bytes: 486_212_372, status: { state: 'installed' } },
  { id: 'whisper-large-v3-turbo', name: 'Whisper large-v3-turbo', kind: 'asr', license: 'MIT', download_bytes: 1_600_000_000, status: { state: 'not_installed' } },
  { id: 'qwen3-1.7b', name: 'Qwen3 1.7B', kind: 'llm', license: 'Apache-2.0', download_bytes: 1_180_000_000, status: { state: 'not_installed' } },
  { id: 'qwen3-8b', name: 'Qwen3 8B', kind: 'llm', license: 'Apache-2.0', download_bytes: 5_000_000_000, status: { state: 'not_installed' } },
  { id: 'yunet-2023mar', name: 'YuNet', kind: 'vision', license: 'MIT', download_bytes: 232_589, status: { state: 'installed' } },
]

describe('tutorial de bienvenida (etapa 10)', () => {
  it('tiene pasos con texto y termina en los modelos', () => {
    expect(STEPS.length).toBeGreaterThanOrEqual(5)
    expect(STEPS.every((s) => s.title && s.body.length)).toBe(true)
    expect(STEPS.at(-1)!.title).toContain('Modelos')
    expect(STEPS.at(-1)!.body.join(' ')).toContain('Nada se descarga sin que lo confirmes')
  })

  it('lista cada herramienta con modelo una vez, con lo que falta y su tamaño y licencia', () => {
    const rows = toolNeeds(TOOLS, models)
    const withReq = new Set(TOOLS.filter((t) => t.requires?.length).map((t) => t.name))
    expect(rows.map((r) => r.tool)).toEqual([...withReq])
    const asr = rows.flatMap((r) => r.needs).find((n) => n.label.startsWith('Transcripción'))!
    expect(asr.installed).toBe(true)
    const llm = rows.flatMap((r) => r.needs).find((n) => n.label === 'Modelo de lenguaje' && !n.installed)!
    expect(llm.suggestion?.id).toBe('qwen3-1.7b') // si falta, se sugiere el más pequeño de su tipo
  })

  it('tamaños legibles', () => {
    expect(sizeLabel(486_212_372)).toBe('464 MB')
    expect(sizeLabel(5_000_000_000)).toBe('4,7 GB')
    expect(sizeLabel(232_589)).toBe('1 MB')
  })
})
