// Menú de clic derecho de los clips y de la línea de tiempo vacía, agrupado por tareas (portapapeles, dividir, audio,
// velocidad y color, grupos, marcador e imán). Solo órdenes que ya existen; cada atajo es el del teclado del editor.
import type { MenuEntry } from '../../shared/ContextMenu'
import type { EditorActions } from '../editor/EditorContext'

export interface ClipMenuContext {
  actions: EditorActions
  /** Clips seleccionados (el clic derecho selecciona el clip si no lo estaba). */
  selectionSize: number
  locked: boolean
  hasClipboard: boolean
  selectedLinked: boolean
  selectedGrouped: boolean
  hasVideoSelected: boolean
  /** Hay algún clip con sonido en la selección y si está silenciado (todos). */
  hasAudio: boolean
  muted: boolean
  setMuted: (muted: boolean) => void
  /** Algún vídeo o imagen (tienen color y efectos). */
  hasVisualMedia: boolean
  /** Un solo clip de vídeo o audio (tiene velocidad). */
  speedable: boolean
  snap: boolean
  toggleSnap: () => void
  openPasteAttributes: () => void
  /** Id del clip compuesto si el clic fue sobre uno (para abrirlo o deshacerlo). */
  compoundId?: string | null
}

/**
 * Acciones que, al llamarse, usan las de `current()` en ese momento. El clic derecho sobre un clip no seleccionado lo
 * selecciona, pero el menú se construye antes de que React aplique esa selección: con las acciones de entonces,
 * «Eliminar» y compañía actuarían sobre la selección anterior.
 */
export function liveActions(current: () => EditorActions): EditorActions {
  return new Proxy({} as EditorActions, {
    get: (_, key) => (...args: unknown[]) => (current()[key as keyof EditorActions] as (...a: unknown[]) => void)(...args),
  })
}

export function clipMenu(c: ClipMenuContext): MenuEntry[] {
  const a = c.actions
  const edit = !c.locked
  const many = c.selectionSize > 1
  return [
    { label: 'Cortar', shortcut: 'Ctrl+X', disabled: !edit, onSelect: () => a.copy(true) },
    { label: 'Copiar', shortcut: 'Ctrl+C', onSelect: () => a.copy(false) },
    { label: 'Pegar', shortcut: 'Ctrl+V', disabled: !c.hasClipboard, onSelect: () => a.paste('normal') },
    { label: 'Eliminar', shortcut: 'Supr', disabled: !edit, onSelect: () => a.deleteSelected(false) },
    { label: 'Eliminar y cerrar hueco', shortcut: 'Mayús+Supr', disabled: !edit, onSelect: () => a.deleteSelected(true) },
    'separator',
    { label: 'Dividir en el cabezal', shortcut: 'S', disabled: !edit, onSelect: a.split },
    'separator',
    { label: 'Separar audio', shortcut: 'Ctrl+Alt+D', disabled: !edit || !c.hasVideoSelected, onSelect: a.detachAudio },
    { label: 'Silenciar', checked: c.muted, disabled: !edit || !c.hasAudio, onSelect: () => c.setMuted(!c.muted) },
    'separator',
    { label: 'Velocidad…', disabled: !c.speedable, onSelect: () => a.openInspector('speed') },
    { label: 'Color…', disabled: !c.hasVisualMedia, onSelect: () => a.openInspector('color') },
    { label: 'Efectos…', disabled: !c.hasVisualMedia, onSelect: () => a.openInspector('effects') },
    { label: 'Pegar atributos…', shortcut: 'Ctrl+Alt+V', disabled: !edit || !c.hasClipboard, onSelect: c.openPasteAttributes },
    'separator',
    c.selectedGrouped
      ? { label: 'Desagrupar', shortcut: 'Ctrl+Mayús+G', disabled: !edit, onSelect: a.ungroup }
      : { label: 'Agrupar', shortcut: 'Ctrl+G', disabled: !edit || !many, onSelect: a.group },
    c.selectedLinked
      ? { label: 'Desvincular', shortcut: 'Ctrl+Mayús+L', disabled: !edit, onSelect: a.unlink }
      : { label: 'Vincular', shortcut: 'Ctrl+L', disabled: !edit || !many, onSelect: a.link },
    'separator',
    { label: 'Crear clip compuesto', disabled: !edit, onSelect: a.compound },
    ...(c.compoundId
      ? [
          { label: 'Abrir clip compuesto', shortcut: 'Doble clic', onSelect: () => a.openCompound(c.compoundId!) },
          { label: 'Deshacer clip compuesto', disabled: !edit, onSelect: () => a.uncompound(c.compoundId!) },
        ]
      : []),
    'separator',
    { label: 'Añadir marcador en el cabezal', shortcut: 'M', onSelect: a.addMarker },
    { label: 'Añadir comentario en el cabezal', onSelect: a.addCommentAtPlayhead },
    'separator',
    { label: 'Imán', shortcut: 'N', checked: c.snap, onSelect: c.toggleSnap },
  ]
}

/** Clic derecho en una zona vacía de una pista. */
export function laneMenu(actions: EditorActions, hasClipboard: boolean, snap: boolean, toggleSnap: () => void): MenuEntry[] {
  return [
    { label: 'Pegar', shortcut: 'Ctrl+V', disabled: !hasClipboard, onSelect: () => actions.paste('normal') },
    { label: 'Pegar insertando', shortcut: 'Ctrl+Mayús+V', disabled: !hasClipboard, onSelect: () => actions.paste('insert') },
    'separator',
    { label: 'Seleccionar todo', shortcut: 'Ctrl+A', onSelect: actions.selectAll },
    { label: 'Añadir marcador en el cabezal', shortcut: 'M', onSelect: actions.addMarker },
    'separator',
    { label: 'Imán', shortcut: 'N', checked: snap, onSelect: toggleSnap },
  ]
}
