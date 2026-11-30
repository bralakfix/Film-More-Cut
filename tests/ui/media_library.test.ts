import { describe, expect, it } from 'vitest'
import type { MediaItem } from '../../app/ui/src/api/types'
import { counts, fold, matches, parseTags, visibleMedia } from '../../app/ui/src/modules/media-library/organize'

const m = (id: string, path: string, extra: Partial<MediaItem> = {}) => ({ id, path, kind: 'video', ...extra }) as MediaItem
const media = [
  m('a', 'D:\Grabaciones\Entrevista Ana.mp4', { folder: 'Entrevistas', tags: ['Día 1', 'plano general'], favorite: true }),
  m('b', 'D:/Grabaciones/recurso_cielo.mov', { folder: 'Recursos', tags: ['cielo'] }),
  m('c', 'D:/musica.mp3'),
]

describe('biblioteca organizada', () => {
  it('filtra por carpeta, favoritos y sin carpeta', () => {
    expect(visibleMedia(media, { folder: 'Entrevistas' }, '').map((x) => x.id)).toEqual(['a'])
    expect(visibleMedia(media, 'fav', '').map((x) => x.id)).toEqual(['a'])
    expect(visibleMedia(media, 'none', '').map((x) => x.id)).toEqual(['c'])
    expect(counts(media, ['Entrevistas', 'Recursos', 'Vacía'])).toEqual({ all: 3, none: 1, fav: 1, folders: { Entrevistas: 1, Recursos: 1, Vacía: 0 } })
  })

  it('busca en nombre, carpeta y etiquetas sin tildes ni mayúsculas', () => {
    expect(fold('Día ÁRBOL')).toBe('dia arbol')
    expect(matches(media[0], 'dia 1')).toBe(true)
    expect(matches(media[0], 'ana general')).toBe(true) // todas las palabras, en cualquier campo
    expect(matches(media[0], 'ana cielo')).toBe(false)
    expect(visibleMedia(media, 'all', 'recursos').map((x) => x.id)).toEqual(['b']) // por carpeta
    expect(visibleMedia(media, 'all', 'MUSICA').map((x) => x.id)).toEqual(['c'])
  })

  it('lee etiquetas separadas por comas', () => {
    expect(parseTags(' Día 1,  plano   general ,, día 1, x')).toEqual(['Día 1', 'plano general', 'x'])
  })
})
