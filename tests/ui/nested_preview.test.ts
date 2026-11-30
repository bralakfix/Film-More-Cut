import { describe, expect, it, vi } from 'vitest'
import type { Clip, ProjectState, Track } from '../../app/ui/src/api/types'
import type { EditorActions } from '../../app/ui/src/modules/editor/EditorContext'
import { clipMenu, type ClipMenuContext } from '../../app/ui/src/modules/timeline/clipMenu'
import { expandCompounds, placeClip, type Sequence } from '../../app/ui/src/render/nested'
import { openSequences, scopedProject } from '../../app/ui/src/state/project'
import type { MenuItem } from '../../app/ui/src/shared/ContextMenu'

const F = 705_600_000
const canvas = { width: 1920, height: 1080 }
const clip = (over: Partial<Clip>): Clip => ({ id: 'c', media_id: 'm', source_in: 0, timeline_start: 0, duration: F, ...over })
const track = (id: string, clips: Clip[], over: Partial<Track> = {}): Track => ({ id, kind: 'video', clips, ...over }) as Track

const seq: Sequence = {
  id: 's1', name: 'Intro',
  tracks: [
    track('in-top', [clip({ id: 'title', media_id: 'img', timeline_start: F, duration: 2 * F, params: { x: 0.1 } })]),
    track('in-v', [clip({ id: 'a', timeline_start: 0, duration: 4 * F, source_in: 10 * F })]),
    track('in-a', [clip({ id: 'snd', timeline_start: 0, duration: 4 * F })], { kind: 'audio', volume_db: -6 }),
  ],
}

describe('clips compuestos en el visor', () => {
  it('despliega el compuesto en sus clips, en el tiempo del montaje y recortados al tramo que muestra', () => {
    const compound = clip({ id: 'k', media_id: null, sequence: 's1', timeline_start: 10 * F, source_in: F, duration: 2 * F })
    const main = [track('v1', [compound, clip({ id: 'after', timeline_start: 20 * F })]), track('a1', [], { kind: 'audio', volume_db: -3 })]
    const { tracks, approximate } = expandCompounds(main, [seq], canvas)
    expect(approximate).toBe(false)
    expect(tracks.map((t) => t.id)).toEqual(['v1~k~in-top', 'v1~k~in-v', 'v1~k~in-a', 'v1', 'a1']) // encima de la pista del compuesto
    const [title, a, snd] = tracks.slice(0, 3).map((t) => t.clips[0])
    expect(title).toMatchObject({ id: 'k~title', timeline_start: 10 * F, duration: 2 * F, source_in: 0 })
    expect(a).toMatchObject({ timeline_start: 10 * F, duration: 2 * F, source_in: 11 * F }) // empieza 1 s dentro de la secuencia
    expect(snd.timeline_start).toBe(10 * F)
    expect(tracks[2]).toMatchObject({ kind: 'audio', volume_db: -6, locked: true })
    expect(tracks[3].clips.map((c) => c.id)).toEqual(['after'])
  })

  it('compone posición, escala, giro y opacidad del grupo, y la velocidad', () => {
    const compound = clip({ id: 'k', media_id: null, sequence: 's1', speed: { num: 2, den: 1 }, duration: F,
      params: { x: 0.25, scale: 0.5, rotation: 90, opacity: 0.5 } })
    const [placed] = placeClip(clip({ id: 'i', duration: 2 * F, params: { x: 0.1, opacity: 0.8 } }), compound, canvas)
    // Desplazado, el clip puede salirse del cuadro: al exportar se recorta antes de mover el grupo (el visor no).
    expect(placed.approximate).toBe(true)
    expect(placeClip(clip({ params: { scale: 0.8 } }), compound, canvas)[0].approximate).toBe(false)
    expect(placed.clip.duration).toBe(F) // al doble de velocidad dura la mitad
    expect(placed.clip.speed).toEqual({ num: 2000, den: 1000 })
    const p = placed.clip.params as Record<string, number>
    // (0,1·1920, 0) girado 90° (horario) y a media escala → (0, 96 px): x = 0,25, y = 96/1080.
    expect(p.x).toBeCloseTo(0.25, 6)
    expect(p.y).toBeCloseTo(96 / 1080, 6)
    expect(p.scale).toBe(0.5)
    expect(p.rotation).toBe(90)
    expect(p.opacity).toBeCloseTo(0.4, 6)
  })

  it('marca la vista previa como aproximada si el compuesto tiene lo que no se reparte', () => {
    const withColor = clip({ id: 'k', media_id: null, sequence: 's1', params: { color: { exposure: 1 } } })
    expect(expandCompounds([track('v1', [withColor])], [seq], canvas).approximate).toBe(true)
    const animated = placeClip(clip({ automation: { x: [{ t: 0, v: 0 }, { t: F, v: 1 }] } }), clip({ sequence: 's1', params: { scale: 2 } }), canvas)
    expect(animated[0].approximate).toBe(true)
    expect(placeClip(clip({ params: { blend_mode: 'screen' } }), clip({ sequence: 's1' }), canvas)[0].approximate).toBe(true)
  })
})

describe('editar dentro de un clip compuesto', () => {
  const project = {
    version: 3,
    document: { id: 'p', timeline: { tracks: [track('v1', [])], markers: [{ id: 'm', time: 0, color: 'red' }] }, sequences: [seq] },
  } as unknown as ProjectState

  it('ve las pistas de la secuencia abierta y vuelve atrás si desaparece', () => {
    const scope = openSequences(project.document, ['s1'])
    expect(scope.map((s) => s.name)).toEqual(['Intro'])
    const inside = scopedProject(project, scope)
    expect(inside.document.timeline.tracks.map((t) => t.id)).toEqual(['in-top', 'in-v', 'in-a'])
    expect(inside.document.timeline.markers).toEqual([]) // los marcadores son del montaje principal
    expect(openSequences(project.document, ['s1', 'borrada'])).toHaveLength(1)
    expect(scopedProject(project, [])).toBe(project)
  })

  it('el menú ofrece crear, abrir y deshacer', () => {
    const actions = { compound: vi.fn(), openCompound: vi.fn(), uncompound: vi.fn() } as unknown as EditorActions
    const base = {
      actions, selectionSize: 1, locked: false, hasClipboard: false, selectedLinked: false, selectedGrouped: false, hasVideoSelected: true,
      hasAudio: true, muted: false, setMuted: vi.fn(), hasVisualMedia: false, speedable: true, snap: true, toggleSnap: vi.fn(),
      openPasteAttributes: vi.fn(),
    } as ClipMenuContext
    const items = clipMenu({ ...base, compoundId: 'k' }).filter((i): i is MenuItem => i !== 'separator')
    items.find((i) => i.label === 'Abrir clip compuesto')!.onSelect?.()
    expect(actions.openCompound).toHaveBeenCalledWith('k')
    items.find((i) => i.label === 'Deshacer clip compuesto')!.onSelect?.()
    expect(actions.uncompound).toHaveBeenCalledWith('k') // el del clic, no la selección anterior al menú
    expect(clipMenu(base).some((i) => i !== 'separator' && i.label === 'Abrir clip compuesto')).toBe(false)
  })
})
