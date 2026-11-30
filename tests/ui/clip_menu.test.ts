import { describe, expect, it, vi } from 'vitest'
import type { EditorActions } from '../../app/ui/src/modules/editor/EditorContext'
import { clipMenu, laneMenu, liveActions, type ClipMenuContext } from '../../app/ui/src/modules/timeline/clipMenu'
import type { MenuEntry, MenuItem } from '../../app/ui/src/shared/ContextMenu'

const actions = () =>
  Object.fromEntries(
    ['copy', 'paste', 'deleteSelected', 'split', 'detachAudio', 'openInspector', 'group', 'ungroup', 'link', 'unlink', 'addMarker',
      'addCommentAtPlayhead', 'selectAll', 'compound', 'openCompound', 'uncompound'].map((k) => [k, vi.fn()]),
  ) as unknown as EditorActions

const ctx = (over: Partial<ClipMenuContext> = {}): ClipMenuContext => ({
  actions: actions(), selectionSize: 1, locked: false, hasClipboard: false, selectedLinked: false, selectedGrouped: false,
  hasVideoSelected: true, hasAudio: true, muted: false, setMuted: vi.fn(), hasVisualMedia: true, speedable: true, snap: true,
  toggleSnap: vi.fn(), openPasteAttributes: vi.fn(), ...over,
})
const find = (items: MenuEntry[], label: string) => items.find((i) => i !== 'separator' && i.label === label) as MenuItem

describe('clic derecho en un clip', () => {
  it('sigue el orden por tareas: portapapeles, dividir, audio, velocidad y color, grupos, marcador e imán', () => {
    const labels = clipMenu(ctx()).map((i) => (i === 'separator' ? '—' : i.label))
    expect(labels).toEqual([
      'Cortar', 'Copiar', 'Pegar', 'Eliminar', 'Eliminar y cerrar hueco', '—', 'Dividir en el cabezal', '—', 'Separar audio', 'Silenciar', '—',
      'Velocidad…', 'Color…', 'Efectos…', 'Pegar atributos…', '—', 'Agrupar', 'Vincular', '—', 'Crear clip compuesto', '—',
      'Añadir marcador en el cabezal',
      'Añadir comentario en el cabezal', '—', 'Imán',
    ])
  })

  it('lleva los atajos del editor y deshabilita lo que no aplica', () => {
    const items = clipMenu(ctx())
    expect(find(items, 'Cortar').shortcut).toBe('Ctrl+X')
    expect(find(items, 'Eliminar y cerrar hueco').shortcut).toBe('Mayús+Supr')
    expect(find(items, 'Pegar').disabled).toBe(true) // portapapeles vacío
    expect(find(items, 'Agrupar').disabled).toBe(true) // un solo clip
    expect(find(items, 'Imán')).toMatchObject({ shortcut: 'N', checked: true })
  })

  it('en una pista bloqueada solo deja lo que no edita', () => {
    const items = clipMenu(ctx({ locked: true, hasClipboard: true }))
    for (const label of ['Cortar', 'Eliminar', 'Eliminar y cerrar hueco', 'Dividir en el cabezal', 'Separar audio', 'Silenciar', 'Pegar atributos…']) {
      expect(find(items, label).disabled, label).toBe(true)
    }
    expect(find(items, 'Copiar').disabled).toBeFalsy()
  })

  it('cada entrada hace lo que ya hacía el editor', () => {
    const c = ctx({ selectionSize: 2, selectedGrouped: true, muted: true })
    const items = clipMenu(c)
    find(items, 'Eliminar y cerrar hueco').onSelect!()
    expect(c.actions.deleteSelected).toHaveBeenCalledWith(true)
    find(items, 'Velocidad…').onSelect!()
    expect(c.actions.openInspector).toHaveBeenCalledWith('speed')
    find(items, 'Desagrupar').onSelect!()
    expect(c.actions.ungroup).toHaveBeenCalled()
    expect(find(items, 'Silenciar').checked).toBe(true)
    find(items, 'Silenciar').onSelect!()
    expect(c.setMuted).toHaveBeenCalledWith(false) // ya silenciado: lo reactiva
  })

  it('una imagen no tiene velocidad y un audio no tiene color ni efectos', () => {
    expect(find(clipMenu(ctx({ speedable: false })), 'Velocidad…').disabled).toBe(true)
    const audio = clipMenu(ctx({ hasVisualMedia: false, hasVideoSelected: false }))
    expect(find(audio, 'Color…').disabled).toBe(true)
    expect(find(audio, 'Efectos…').disabled).toBe(true)
    expect(find(audio, 'Separar audio').disabled).toBe(true)
  })
})

describe('acciones del menú', () => {
  it('usan las acciones vigentes al pulsar, no las de cuando se abrió el menú', () => {
    // El clic derecho sobre un clip no seleccionado cambia la selección después de construir el menú.
    const before = actions()
    const after = actions()
    let current = before
    const items = clipMenu(ctx({ actions: liveActions(() => current) }))
    current = after
    find(items, 'Eliminar').onSelect!()
    find(items, 'Dividir en el cabezal').onSelect!()
    expect(after.deleteSelected).toHaveBeenCalledWith(false)
    expect(after.split).toHaveBeenCalled()
    expect(before.deleteSelected).not.toHaveBeenCalled()
  })
})

describe('clic derecho en una zona vacía de pista', () => {
  it('pegar, seleccionar todo, marcador e imán', () => {
    const a = actions()
    const items = laneMenu(a, true, false, vi.fn())
    expect(items.filter((i) => i !== 'separator').map((i) => (i as MenuItem).label)).toEqual([
      'Pegar', 'Pegar insertando', 'Seleccionar todo', 'Añadir marcador en el cabezal', 'Imán',
    ])
    find(items, 'Pegar insertando').onSelect!()
    expect(a.paste).toHaveBeenCalledWith('insert')
  })
})
