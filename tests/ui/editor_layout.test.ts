import { describe, expect, it, vi } from 'vitest'
import type { Clip, MediaItem, Track } from '../../app/ui/src/api/types'
import type { EditorActions } from '../../app/ui/src/modules/editor/EditorContext'
import { clampSize, DEFAULT_SIZES, inspectorTabs, parseSizes, pickTab, summarize } from '../../app/ui/src/modules/editor/layout'
import { buildMenus, type AppCommands, type EditorCommands } from '../../app/ui/src/modules/editor/menus'
import type { MenuItem } from '../../app/ui/src/shared/ContextMenu'

const media = (id: string, kind: string, audio = false) => ({ id, kind, probe: { audio: audio ? {} : null } }) as unknown as MediaItem
const clip = (id: string, extra: Partial<Clip> = {}) => ({ id, timeline_start: 0, duration: 1, ...extra }) as Clip
const track = (id: string, kind: string, clips: Clip[]) => ({ id, kind, clips }) as unknown as Track

const MEDIA = new Map([
  ['v', media('v', 'video', true)],
  ['mute', media('mute', 'video', false)],
  ['img', media('img', 'image')],
  ['a', media('a', 'audio')],
])
const TRACKS = [
  track('t1', 'video', [clip('cv', { media_id: 'v' }), clip('cm', { media_id: 'mute' }), clip('ci', { media_id: 'img' })]),
  track('t2', 'audio', [clip('ca', { media_id: 'a' }), clip('cd', { media_id: 'v' })]),
  track('t3', 'graphics', [clip('cg', { scene: {} as Clip['scene'] })]),
]
const tabsFor = (ids: string[], trackId: string | null = null) => inspectorTabs(summarize(TRACKS, new Set(ids), trackId, MEDIA))

describe('inspector según lo seleccionado', () => {
  it('sin selección: el proyecto y el audio del montaje; con una pista: la pista', () => {
    expect(tabsFor([])).toEqual(['project', 'audio'])
    expect(tabsFor([], 't2')).toEqual(['track'])
    expect(tabsFor([], 'no-existe')).toEqual(['project', 'audio'])
  })

  it('un vídeo con sonido: Vídeo, Audio, Color, Efectos y Velocidad', () => {
    expect(tabsFor(['cv'])).toEqual(['video', 'audio', 'color', 'effects', 'speed'])
  })

  it('cada tipo de clip ve solo lo que le sirve', () => {
    expect(tabsFor(['cm'])).toEqual(['video', 'color', 'effects', 'speed']) // vídeo sin sonido
    expect(tabsFor(['ci'])).toEqual(['video', 'color', 'effects']) // imagen: sin velocidad
    expect(tabsFor(['ca'])).toEqual(['audio', 'speed'])
    expect(tabsFor(['cd'])).toEqual(['audio', 'speed']) // vídeo en una pista de sonido: es su audio separado
    expect(tabsFor(['cg'])).toEqual(['graphic', 'video']) // gráfico: sin color ni efectos de vídeo
  })

  it('con varios clips no hay velocidad (es de un solo clip)', () => {
    expect(tabsFor(['cv', 'ca'])).toEqual(['video', 'audio', 'color', 'effects'])
  })

  it('se mantiene la pestaña elegida mientras exista; si no, la primera', () => {
    expect(pickTab(['video', 'audio', 'color'], 'color')).toBe('color')
    expect(pickTab(['audio', 'speed'], 'color')).toBe('audio')
    expect(pickTab(['project', 'audio'], null)).toBe('project')
  })
})

describe('tamaños de las zonas', () => {
  it('respeta los límites y deja sitio al visor', () => {
    expect(clampSize('left', 100, DEFAULT_SIZES, 1920)).toBe(220)
    expect(clampSize('left', 900, DEFAULT_SIZES, 1920)).toBe(520)
    // En una ventana estrecha el visor conserva 320 px: 1000 − 330 (inspector) − 320 = 350.
    expect(clampSize('left', 500, DEFAULT_SIZES, 1000)).toBe(350)
    expect(clampSize('timeline', 900, DEFAULT_SIZES, 800)).toBe(600)
  })

  it('lee lo guardado y descarta lo que no vale', () => {
    expect(parseSizes(null)).toEqual(DEFAULT_SIZES)
    expect(parseSizes('no es json')).toEqual(DEFAULT_SIZES)
    expect(parseSizes(JSON.stringify({ left: 400, right: 'x', timeline: 9999 }))).toEqual({ left: 400, right: 330, timeline: 620 })
  })
})

describe('barra de menús', () => {
  const actions = Object.fromEntries(
    ['split', 'deleteSelected', 'copy', 'paste', 'placeSource', 'detachAudio', 'link', 'unlink', 'group', 'ungroup', 'selectAll',
      'addMarker', 'addCommentAtPlayhead'].map((k) => [k, vi.fn()]),
  ) as unknown as EditorActions
  const app: AppCommands = {
    canUndo: true, canRedo: false, undo: vi.fn(), redo: vi.fn(), closeProject: vi.fn(), exportProject: vi.fn(), openDiagnostics: vi.fn(),
    importMedia: null,
  }
  const ed = (over: Partial<EditorCommands> = {}): EditorCommands => ({
    actions, selectionSize: 0, selectedLinked: false, selectedGrouped: false, hasVideoSelected: false, hasClipboard: false,
    hasSource: false, snap: true, toggleSnap: vi.fn(), showSubtitles: true, toggleSubtitles: vi.fn(), togglePlay: vi.fn(),
    zoomIn: vi.fn(), zoomOut: vi.fn(), showingSource: false, toggleSource: vi.fn(), openPasteAttributes: vi.fn(), openPanel: vi.fn(),
    openModels: vi.fn(), playhead: () => 0, selectedSpan: null, ...over,
  })
  const item = (menus: ReturnType<typeof buildMenus>, menu: string, label: string) =>
    menus.find((m) => m.label === menu)!.items.find((i) => i !== 'separator' && i.label === label) as MenuItem

  it('tiene los menús habituales en español', () => {
    expect(buildMenus(app, ed()).map((m) => m.label)).toEqual(['Archivo', 'Editar', 'Herramientas', 'Ver', 'Ayuda'])
  })

  it('los atajos son los del teclado del editor y lo no disponible sale deshabilitado', () => {
    const menus = buildMenus(app, ed())
    expect(item(menus, 'Editar', 'Deshacer')).toMatchObject({ shortcut: 'Ctrl+Z', disabled: false })
    expect(item(menus, 'Editar', 'Rehacer')).toMatchObject({ shortcut: 'Ctrl+Y', disabled: true })
    expect(item(menus, 'Editar', 'Eliminar')).toMatchObject({ shortcut: 'Supr', disabled: true }) // nada seleccionado
    expect(item(menus, 'Herramientas', 'Dividir en el cabezal').shortcut).toBe('S')
    expect(item(menus, 'Herramientas', 'Agrupar')).toMatchObject({ shortcut: 'Ctrl+G', disabled: true })
    expect(item(menus, 'Archivo', 'Importar medios…').disabled).toBe(true) // sin selector de archivos (navegador)
    expect(item(menus, 'Ver', 'Imán')).toMatchObject({ shortcut: 'N', checked: true })
  })

  it('cada entrada llama a la acción que ya existe', () => {
    const e = ed({ selectionSize: 2, hasClipboard: true, selectedGrouped: true })
    const menus = buildMenus(app, e)
    item(menus, 'Editar', 'Eliminar y cerrar hueco').onSelect!()
    expect(actions.deleteSelected).toHaveBeenCalledWith(true)
    item(menus, 'Editar', 'Pegar insertando').onSelect!()
    expect(actions.paste).toHaveBeenCalledWith('insert')
    item(menus, 'Herramientas', 'Desagrupar').onSelect!() // con un grupo seleccionado, la entrada cambia
    expect(actions.ungroup).toHaveBeenCalled()
    item(menus, 'Ver', 'Historial…').onSelect!()
    expect(e.openPanel).toHaveBeenCalledWith('history')
    item(menus, 'Archivo', 'Cerrar proyecto').onSelect!()
    expect(app.closeProject).toHaveBeenCalled()
  })

  it('sin proyecto solo queda la ayuda', () => {
    expect(buildMenus(null, null).map((m) => m.label)).toEqual(['Ayuda'])
  })
})
