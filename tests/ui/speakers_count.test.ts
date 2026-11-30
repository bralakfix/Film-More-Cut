import { describe, expect, it } from 'vitest'
import { rememberedCount, requestedLabel } from '../../app/ui/src/modules/captions/SpeakersBox'

const store = (v: Record<string, string>) => ({ getItem: (k: string) => v[k] ?? null })

describe('Separar hablantes: número de personas elegido', () => {
  it('se recuerda por medio y solo se aceptan valores válidos', () => {
    expect(rememberedCount('m1', store({ 'vedit.speakers.count.m1': '3' }))).toBe('3')
    expect(rememberedCount('m2', store({ 'vedit.speakers.count.m1': '3' }))).toBe('auto')
    expect(rememberedCount('m1', store({ 'vedit.speakers.count.m1': '99' }))).toBe('auto')
    expect(rememberedCount('m1', null)).toBe('auto')
    expect(rememberedCount('m1', { getItem: () => { throw new Error('bloqueado') } })).toBe('auto')
  })

  it('cada análisis dice lo que se pidió', () => {
    expect(requestedLabel(2)).toBe('pediste 2 personas')
    expect(requestedLabel(1)).toBe('pediste 1 persona')
    expect(requestedLabel(null)).toBe('lo decidió el programa')
    expect(requestedLabel(undefined)).toBe('lo decidió el programa')
  })
})

describe('Guardar la voz de un hablante', async () => {
  const { saveVoiceBlocker } = await import('../../app/ui/src/modules/captions/SpeakersBox')
  it('hace falta su huella y un nombre propio', () => {
    expect(saveVoiceBlocker({ id: 0, label: 'Ana', has_print: true })).toBeNull()
    expect(saveVoiceBlocker({ id: 0, label: 'Hablante 1', has_print: true })).toMatch(/nombre/)
    expect(saveVoiceBlocker({ id: 2, label: 'Ana', has_print: false })).toMatch(/vuelve a separar/)
  })
})
