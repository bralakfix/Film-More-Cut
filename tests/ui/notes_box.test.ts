import { describe, expect, it } from 'vitest'
import type { CommentItem } from '../../app/ui/src/api/types'
import {
  DEFAULT_HEIGHT, HEIGHT_KEY, MAX_HEIGHT, clearDraft, draftKey, noteMarks, noteStatus, parseDraft, readDraft, readHeight,
  sourceTimeAt, visibleNotes, writeDraft, writeHeight, type DraftStore,
} from '../../app/ui/src/modules/preview/notes'

const F = 705_600_000

/** Almacenamiento de prueba (como localStorage); `broken` simula uno que falla (lleno, bloqueado…). */
function store(broken = false): DraftStore & { data: Map<string, string> } {
  const data = new Map<string, string>()
  const guard = () => {
    if (broken) throw new Error('QuotaExceededError')
  }
  return {
    data,
    getItem: (k) => (guard(), data.get(k) ?? null),
    setItem: (k, v) => (guard(), void data.set(k, v)),
    removeItem: (k) => (guard(), void data.delete(k)),
  }
}

const note = (id: string, media: string, s: number, over: Partial<CommentItem> = {}): CommentItem => ({
  id, text: id, type: 'general', status: 'pending', result: null, created_at: `2026-11-10T00:00:0${id.length}Z`,
  project_version: 1, timeline_time: 0, time: 0, orphaned: true, anchor: { media_id: media, clip_id: null, source_time: s * F },
  ...over,
})

describe('borrador por proyecto y medio', () => {
  it('se guarda con su texto y su tipo y se vuelve a leer', () => {
    const s = store()
    const k = draftKey('p1', 'm1')
    expect(k).toBe('vedit.notes.draft.p1.m1')
    expect(draftKey('p1', 'm2')).not.toBe(k)
    expect(writeDraft(s, k, { text: 'Idea a medias', type: 'cut' })).toBe(true)
    expect(readDraft(s, k)).toEqual({ ok: true, draft: { text: 'Idea a medias', type: 'cut' } })
  })

  it('vacío y de tipo Idea no deja nada guardado; con otro tipo sí se recuerda el tipo', () => {
    const s = store()
    const k = draftKey('p', 'm')
    writeDraft(s, k, { text: 'x', type: 'general' })
    writeDraft(s, k, { text: '', type: 'general' })
    expect(s.data.has(k)).toBe(false)
    writeDraft(s, k, { text: '', type: 'audio' })
    expect(readDraft(s, k).draft).toEqual({ text: '', type: 'audio' })
  })

  it('se borra solo cuando se pide (al añadir la nota)', () => {
    const s = store()
    const k = draftKey('p', 'm')
    writeDraft(s, k, { text: 'hola', type: 'general' })
    expect(clearDraft(s, k)).toBe(true)
    expect(readDraft(s, k).draft).toBeNull()
  })

  it('si el almacenamiento falla, se informa (false) sin lanzar', () => {
    const bad = store(true)
    expect(writeDraft(bad, 'k', { text: 'no se pierde en pantalla', type: 'general' })).toBe(false)
    expect(readDraft(bad, 'k')).toEqual({ ok: false, draft: null })
    expect(clearDraft(bad, 'k')).toBe(false)
    expect(writeDraft(null, 'k', { text: 'x', type: 'general' })).toBe(false)
  })

  it('un borrador dañado o con un tipo desconocido no rompe nada', () => {
    expect(parseDraft('no es json')).toBeNull()
    expect(parseDraft('{"text": 3}')).toBeNull()
    expect(parseDraft('{"text": "a", "type": "inventado"}')).toEqual({ text: 'a', type: 'general' })
    expect(parseDraft(null)).toBeNull()
  })

  it('la altura del recuadro se recuerda dentro de sus límites', () => {
    const s = store()
    expect(readHeight(s)).toBe(DEFAULT_HEIGHT)
    writeHeight(s, 300)
    expect(readHeight(s)).toBe(300)
    writeHeight(s, 99999)
    expect(readHeight(s)).toBe(MAX_HEIGHT)
    s.data.set(HEIGHT_KEY, 'basura')
    expect(readHeight(s)).toBe(DEFAULT_HEIGHT)
    expect(readHeight(store(true))).toBe(DEFAULT_HEIGHT)
  })
})

describe('lista de notas', () => {
  const list = [note('b', 'm1', 30), note('a', 'm1', 10), note('c', 'm2', 5), note('d', 'm1', 10, { anchor: null })]

  it('este medio, ordenadas por su instante en el original; sin anclaje no salen', () => {
    expect(visibleNotes(list, 'm1', 'media').map((c) => c.id)).toEqual(['a', 'b'])
  })

  it('todo el proyecto: primero las del medio abierto y después las de los demás', () => {
    expect(visibleNotes(list, 'm1', 'project').map((c) => c.id)).toEqual(['a', 'b', 'c'])
    expect(visibleNotes(list, 'm2', 'project').map((c) => c.id)).toEqual(['c', 'a', 'b'])
  })

  it('el estado dice dónde está y qué hizo la IA', () => {
    expect(noteStatus(note('x', 'm', 0))).toBe('sin colocar en la línea de tiempo · pendiente de interpretar')
    expect(noteStatus(note('x', 'm', 0, { orphaned: false, status: 'accepted' }))).toBe('en la línea de tiempo · aplicada')
  })

  it('el instante actual se convierte en un source_time dentro del medio', () => {
    expect(sourceTimeAt(2.5, 10 * F)).toBe(2.5 * F)
    expect(sourceTimeAt(-1, 10 * F)).toBe(0)
    expect(sourceTimeAt(99, 10 * F)).toBe(10 * F)
  })

  it('marcas de notas: solo las de este medio, de tipo «note» (distintas de los destacados)', () => {
    expect(noteMarks(list, 'm1')).toEqual([
      { start: 30, end: 30, kind: 'note' },
      { start: 10, end: 10, kind: 'note' },
    ])
  })
})
