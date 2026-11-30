// Biblioteca organizada (Fase 11): qué medios se ven según la carpeta elegida, los favoritos y la búsqueda. Lógica pura.
import type { MediaItem } from '../../api/types'
import { fileName } from '../../shared/media'

/** «all»: todos; «none»: sin carpeta; «fav»: favoritos; otro valor: el nombre de una carpeta. */
export type LibraryView = 'all' | 'none' | 'fav' | { folder: string }

/** Sin tildes ni mayúsculas, para buscar «dia» y encontrar «Día». */
export const fold = (s: string): string => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()

export function inView(m: MediaItem, view: LibraryView): boolean {
  if (view === 'all') return true
  if (view === 'none') return !m.folder
  if (view === 'fav') return !!m.favorite
  return m.folder === view.folder
}

/** La búsqueda mira el nombre del archivo, la carpeta y las etiquetas; varias palabras deben aparecer todas. */
export function matches(m: MediaItem, query: string): boolean {
  const words = fold(query).split(/\s+/).filter(Boolean)
  if (!words.length) return true
  const hay = fold([fileName(m.path), m.folder ?? '', ...(m.tags ?? [])].join(' '))
  return words.every((w) => hay.includes(w))
}

export const visibleMedia = (media: MediaItem[], view: LibraryView, query: string): MediaItem[] =>
  media.filter((m) => inView(m, view) && matches(m, query))

/** Cuántos medios hay en cada vista (para las pestañas). */
export function counts(media: MediaItem[], folders: string[]): { all: number; none: number; fav: number; folders: Record<string, number> } {
  return {
    all: media.length,
    none: media.filter((m) => !m.folder).length,
    fav: media.filter((m) => m.favorite).length,
    folders: Object.fromEntries(folders.map((f) => [f, media.filter((m) => m.folder === f).length])),
  }
}

/** Etiquetas escritas separadas por comas → lista limpia (sin vacías ni repetidas). */
export function parseTags(text: string): string[] {
  const out: string[] = []
  for (const raw of text.split(',')) {
    const t = raw.trim().replace(/\s+/g, ' ')
    if (t && !out.some((x) => fold(x) === fold(t))) out.push(t.slice(0, 30))
  }
  return out
}
