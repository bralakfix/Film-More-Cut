import { describe, expect, it } from 'vitest'
import type { ColorPreset, MediaItem, PluginInfo, Track } from '../../app/ui/src/api/types'
import {
  animationKeyframes, buildResources, clipAt, isSticker, planFor, searchResources, visualClips, MAX_EFFECTS,
  type AnimationPreset, type Resource,
} from '../../app/ui/src/modules/library/resources'

const F = 705_600_000
const FRAME = F / 30

const plugin = (id: string, type: string, extra: Partial<PluginInfo> = {}): PluginInfo => ({
  id, path: id, source: 'builtin', status: 'loaded', name: id.split('.').pop()!, version: '1', type, permissions: [], errors: [], ...extra,
})
const plugins: PluginInfo[] = [
  plugin('builtin.graphics.title', 'graphics_template', { name: 'Título', description: 'Texto grande centrado', has_card: true }),
  plugin('builtin.graphics.sticker-arrow-pulse', 'graphics_template', { name: 'Flecha que late' }),
  plugin('builtin.graphics.arrow', 'graphics_template', { name: 'Flecha' }),
  plugin('builtin.effect.vignette', 'effect', { name: 'Viñeta', preview: 'approximate' }),
  plugin('builtin.effect.blur', 'effect', { name: 'Desenfoque' }),
  plugin('builtin.transition.dissolve', 'transition', { name: 'Disolución' }),
  plugin('user.effect.roto', 'effect', { status: 'rejected' }),
]
const colors: ColorPreset[] = [{ id: 'calido', name: 'Cálido', color: { temperature: 10 }, builtin: true }]
const anims: AnimationPreset[] = [
  { id: 'latido', name: 'Latido', kind: 'loop', default_duration: 0.8, tracks: { zoom: [{ u: 0, v: 1 }, { u: 0.5, v: 1.08 }, { u: 1, v: 1 }] } },
  { id: 'aparecer', name: 'Aparecer deslizando', kind: 'in', default_duration: 0.5,
    tracks: { opacity: [{ u: 0, v: 0, ease: 'ease_out' }, { u: 1, v: 1 }], x: [{ u: 0, v: -0.15 }, { u: 1, v: 0 }] } },
]
const all = buildResources(plugins, colors, anims, (id) => `/api/plugins/${id}/card`)

const media = new Map<string, MediaItem>([
  ['v', { id: 'v', kind: 'video' } as MediaItem],
  ['a', { id: 'a', kind: 'audio' } as MediaItem],
])
const clip = (id: string, start: number, extra: Record<string, unknown> = {}) =>
  ({ id, media_id: 'v', source_in: 0, timeline_start: start * F, duration: 2 * F, ...extra })
const tracks = [
  { id: 'g', kind: 'graphics', name: 'Gráficos', clips: [clip('gfx', 0, { media_id: null, scene: { nodes: [] } })] },
  { id: 'v1', kind: 'video', name: 'Vídeo', clips: [clip('c1', 0), clip('c2', 2, { params: { effects: Array(MAX_EFFECTS).fill({ plugin: 'x' }) } })] },
  { id: 'au', kind: 'audio', name: 'Audio', clips: [clip('s1', 0, { media_id: 'a' })] },
] as unknown as Track[]

describe('catálogo de la biblioteca', () => {
  it('reparte los plugins, filtros y animaciones por pestaña', () => {
    expect(all.text.map((r) => r.ref)).toEqual(['builtin.graphics.title'])
    expect(all.stickers.map((r) => r.name)).toEqual(['Flecha', 'Flecha que late'])
    expect(all.effects.map((r) => r.name)).toEqual(['Desenfoque', 'Viñeta']) // el rechazado no sale; orden por nombre
    expect(all.effects[1].badge).toBe('Vista previa aproximada')
    expect(all.transitions).toHaveLength(1)
    expect(all.filters[0]).toMatchObject({ kind: 'color', name: 'Cálido' })
    expect(all.animations.map((r) => [r.slot, r.badge])).toEqual([['in', 'Entrada'], ['loop', 'Bucle']])
    expect(all.text[0].card).toBe('/api/plugins/builtin.graphics.title/card')
    expect(all.stickers[0].card).toBeUndefined() // sin vista previa: la tarjeta pone un icono
    expect(isSticker('builtin.graphics.sticker-tag-new') && !isSticker('builtin.graphics.title')).toBe(true)
  })

  it('busca sin tildes ni mayúsculas y con varias palabras', () => {
    expect(searchResources(all.effects, 'VINETA').map((r) => r.name)).toEqual(['Viñeta'])
    expect(searchResources(all.text, 'texto centrado')).toHaveLength(1)
    expect(searchResources(all.text, 'texto lateral')).toHaveLength(0)
    expect(searchResources(all.effects, '   ')).toHaveLength(2)
    expect(searchResources(all.animations, 'bucle').map((r) => r.ref)).toEqual(['latido'])
  })
})

describe('qué hace cada recurso', () => {
  const find = (tab: keyof typeof all, ref: string): Resource => all[tab].find((r) => r.ref.endsWith(ref))!

  it('un texto o sticker se añade en el instante y la pista de gráficos', () => {
    const plan = planFor(find('text', 'title'), { time: 3 * F, trackId: 'g', clipIds: [] }, tracks, media, FRAME)
    expect(plan).toEqual({ ok: true, label: 'Añadir «Título»',
      ops: [{ op: 'graphic.add', template: { id: 'builtin.graphics.title' }, start: 3 * F, track_id: 'g' }] })
  })

  it('un efecto se añade al final de la lista de cada clip, en un solo paso', () => {
    const plan = planFor(find('effects', 'blur'), { time: 0, clipIds: ['c1', 's1', 'gfx'] }, tracks, media, FRAME)
    expect(plan).toEqual({ ok: true, label: 'Efecto «Desenfoque»',
      ops: [{ op: 'clip.update', clip_ids: ['c1'], params: { effects: [{ plugin: 'builtin.effect.blur' }] } }] })
    const full = planFor(find('effects', 'blur'), { time: 0, clipIds: ['c2'] }, tracks, media, FRAME)
    expect(full).toEqual({ ok: false, reason: `Un clip admite como mucho ${MAX_EFFECTS} efectos.` })
  })

  it('filtros, transiciones y animaciones van a los clips de imagen', () => {
    expect(planFor(find('filters', 'calido'), { time: 0, clipIds: ['c1', 'c2'] }, tracks, media, FRAME)).toEqual({
      ok: true, label: 'Filtro «Cálido» a 2 clips', ops: [{ op: 'clip.update', clip_ids: ['c1', 'c2'], params: { color: { temperature: 10 } } }] })
    expect(planFor(find('transitions', 'dissolve'), { time: 0, clipIds: ['c2'] }, tracks, media, FRAME)).toEqual({
      ok: true, label: 'Transición «Disolución»', ops: [{ op: 'transition.set', clip_id: 'c2', plugin: 'builtin.transition.dissolve', duration: 15 * FRAME }] })
    expect(planFor(find('animations', 'aparecer'), { time: 0, clipIds: ['c1'] }, tracks, media, FRAME)).toEqual({
      ok: true, label: 'Animación de entrada «Aparecer deslizando»', ops: [{ op: 'clip.animate', clip_ids: ['c1'], slot: 'in', preset: 'aparecer' }] })
  })

  it('explica por qué no se puede aplicar', () => {
    expect(planFor(find('effects', 'blur'), { time: 0, clipIds: [] }, tracks, media, FRAME)).toMatchObject({ ok: false, reason: expect.stringContaining('Selecciona') })
    expect(planFor(find('effects', 'blur'), { time: 0, clipIds: ['s1', 'gfx'] }, tracks, media, FRAME)).toEqual({
      ok: false, reason: 'Este recurso solo se aplica a clips de vídeo o imagen.' })
  })

  it('encuentra el clip bajo el puntero y solo cuenta los de imagen', () => {
    expect(clipAt(tracks[1], 2.5 * F)?.id).toBe('c2')
    expect(clipAt(tracks[1], 4 * F)).toBeNull() // el final del clip ya no es suyo
    expect(visualClips(tracks, ['c1', 's1', 'gfx'], media).map((c) => c.id)).toEqual(['c1'])
  })
})

describe('muestra de la animación en la tarjeta', () => {
  it('un fotograma clave por cada u, con los parámetros que no anima en su valor neutro', () => {
    const kf = animationKeyframes(anims[1])
    expect(kf.map((k) => k.offset)).toEqual([0, 1])
    expect(kf[0]).toMatchObject({ opacity: 0, easing: 'ease-out' })
    expect(kf[0].transform).toBe('translate(-45%, 0%) scale(1) rotate(0deg)')
    expect(kf[1]).toMatchObject({ opacity: 1, transform: 'translate(0%, 0%) scale(1) rotate(0deg)' })
    expect(animationKeyframes(anims[0]).map((k) => k.transform)).toEqual([
      'translate(0%, 0%) scale(1) rotate(0deg)', 'translate(0%, 0%) scale(1.08) rotate(0deg)', 'translate(0%, 0%) scale(1) rotate(0deg)'])
  })
})

describe('diseños guardados antes de la biblioteca nueva', () => {
  it('la pestaña «graphics» de antes abre «Texto», y una desconocida, «Medios»', async () => {
    const { cleanLayout } = await import('../../app/ui/src/modules/editor/layout')
    expect(cleanLayout({ library: 'graphics' })?.library).toBe('text')
    expect(cleanLayout({ library: 'animations' })?.library).toBe('animations')
    expect(cleanLayout({ library: 'nada' })?.library).toBe('media')
  })
})
