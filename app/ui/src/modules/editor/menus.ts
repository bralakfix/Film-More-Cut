// Barra de menús (Archivo, Editar, Herramientas, Ver, Ayuda), la habitual en las aplicaciones de escritorio. Solo órdenes que ya existen en el editor;
// cada atajo es el que tiene esa acción en el mapa de atajos (los de fábrica o los que haya cambiado el usuario).
import type { MenuEntry } from '../../shared/ContextMenu'
import type { EditorActions } from './EditorContext'
import type { ExtraPanel } from './layout'
import { type ActionId, comboLabel, defaultKeymap } from './shortcuts'

export interface Menu {
  id: string
  label: string
  items: MenuEntry[]
}

/** Lo que la barra puede hacer con el proyecto abierto (o nada, en la pantalla de inicio). */
export interface AppCommands {
  canUndo: boolean
  canRedo: boolean
  undo: () => void
  redo: () => void
  closeProject: () => void
  exportProject: () => void
  openDiagnostics: () => void
  /** Elegir archivos para importar (solo en la app de escritorio). */
  importMedia: (() => void) | null
}

/** Lo que aporta el editor: sus acciones y el estado que decide qué está disponible o marcado. */
export interface EditorCommands {
  actions: EditorActions
  selectionSize: number
  selectedLinked: boolean
  selectedGrouped: boolean
  hasVideoSelected: boolean
  hasClipboard: boolean
  hasSource: boolean
  snap: boolean
  toggleSnap: () => void
  showSubtitles: boolean
  toggleSubtitles: () => void
  /** Abrir la ventana de Tareas al empezar un proceso largo (sin tocar el panel lateral). */
  autoOpenJobs?: boolean
  toggleAutoOpenJobs?: () => void
  togglePlay: () => void
  zoomIn: () => void
  zoomOut: () => void
  showingSource: boolean
  toggleSource: () => void
  openPasteAttributes: () => void
  openPanel: (panel: ExtraPanel) => void
  openModels: () => void
  /** Cabezal (flicks) y tramo de los clips seleccionados: los usa la ventana de exportación. */
  playhead: () => number
  selectedSpan: { start: number; end: number } | null
  /** Primera tecla de cada acción, para mostrarla (si falta, las de fábrica). */
  keyLabel?: (id: ActionId) => string | undefined
  openShortcuts?: () => void
  /** Zonas laterales visibles y diseños de la interfaz. */
  showLibrary?: boolean
  showInspector?: boolean
  toggleLibrary?: () => void
  toggleInspector?: () => void
  openLayouts?: () => void
}

const FACTORY = defaultKeymap()
const factoryLabel = (id: ActionId) => (FACTORY[id][0] ? comboLabel(FACTORY[id][0]) : undefined)

export function buildMenus(app: AppCommands | null, ed: EditorCommands | null): Menu[] {
  if (!app || !ed) {
    return [{ id: 'help', label: 'Ayuda', items: [{ label: 'Diagnóstico…', onSelect: app?.openDiagnostics }] }]
  }
  const a = ed.actions
  const sel = ed.selectionSize > 0
  const k = ed.keyLabel ?? factoryLabel
  return [
    {
      id: 'file', label: 'Archivo',
      items: [
        { label: 'Importar medios…', disabled: !app.importMedia, onSelect: app.importMedia ?? undefined },
        { label: 'Exportar…', onSelect: app.exportProject },
        'separator',
        { label: 'Cerrar proyecto', onSelect: app.closeProject },
      ],
    },
    {
      id: 'edit', label: 'Editar',
      items: [
        { label: 'Deshacer', shortcut: k('undo'), disabled: !app.canUndo, onSelect: app.undo },
        { label: 'Rehacer', shortcut: k('redo'), disabled: !app.canRedo, onSelect: app.redo },
        'separator',
        { label: 'Cortar', shortcut: k('cut'), disabled: !sel, onSelect: () => a.copy(true) },
        { label: 'Copiar', shortcut: k('copy'), disabled: !sel, onSelect: () => a.copy(false) },
        { label: 'Pegar', shortcut: k('paste'), disabled: !ed.hasClipboard, onSelect: () => a.paste('normal') },
        { label: 'Pegar insertando', shortcut: k('pasteInsert'), disabled: !ed.hasClipboard, onSelect: () => a.paste('insert') },
        { label: 'Pegar sobrescribiendo', disabled: !ed.hasClipboard, onSelect: () => a.paste('overwrite') },
        { label: 'Pegar atributos…', shortcut: k('pasteAttributes'), disabled: !ed.hasClipboard || !sel, onSelect: ed.openPasteAttributes },
        'separator',
        { label: 'Eliminar', shortcut: k('delete'), disabled: !sel, onSelect: () => a.deleteSelected(false) },
        { label: 'Eliminar y cerrar hueco', shortcut: k('deleteRipple'), disabled: !sel, onSelect: () => a.deleteSelected(true) },
        'separator',
        { label: 'Seleccionar todo', shortcut: k('selectAll'), onSelect: a.selectAll },
      ],
    },
    {
      id: 'tools', label: 'Herramientas',
      items: [
        { label: 'Dividir en el cabezal', shortcut: k('split'), onSelect: a.split },
        { label: 'Insertar el medio elegido', shortcut: k('insertSource'), disabled: !ed.hasSource, onSelect: () => a.placeSource('insert') },
        { label: 'Sobrescribir con el medio elegido', shortcut: k('overwriteSource'), disabled: !ed.hasSource, onSelect: () => a.placeSource('overwrite') },
        'separator',
        { label: 'Separar audio', shortcut: k('detachAudio'), disabled: !ed.hasVideoSelected, onSelect: a.detachAudio },
        ed.selectedLinked
          ? { label: 'Desvincular', shortcut: k('unlink'), onSelect: a.unlink }
          : { label: 'Vincular', shortcut: k('link'), disabled: ed.selectionSize < 2, onSelect: a.link },
        ed.selectedGrouped
          ? { label: 'Desagrupar', shortcut: k('ungroup'), onSelect: a.ungroup }
          : { label: 'Agrupar', shortcut: k('group'), disabled: ed.selectionSize < 2, onSelect: a.group },
        'separator',
        { label: 'Añadir marcador', shortcut: k('marker'), onSelect: a.addMarker },
        { label: 'Añadir comentario en el cabezal', onSelect: a.addCommentAtPlayhead },
        'separator',
        { label: 'Edición con IA…', onSelect: () => ed.openPanel('ai') },
        { label: 'Comentarios e IA…', onSelect: () => ed.openPanel('comments') },
        { label: 'Versiones del montaje…', onSelect: () => ed.openPanel('versions') },
      ],
    },
    {
      id: 'view', label: 'Ver',
      items: [
        { label: 'Reproducir / pausar', shortcut: k('playPause'), onSelect: ed.togglePlay },
        { label: ed.showingSource ? 'Volver al montaje' : 'Ver el medio original', onSelect: ed.toggleSource },
        'separator',
        { label: 'Imán', shortcut: k('snap'), checked: ed.snap, onSelect: ed.toggleSnap },
        { label: 'Subtítulos en la vista previa', checked: ed.showSubtitles, onSelect: ed.toggleSubtitles },
        { label: 'Acercar la línea de tiempo', shortcut: k('zoomIn'), onSelect: ed.zoomIn },
        { label: 'Alejar la línea de tiempo', shortcut: k('zoomOut'), onSelect: ed.zoomOut },
        'separator',
        { label: 'Bibliotecas', checked: ed.showLibrary ?? true, disabled: !ed.toggleLibrary, onSelect: ed.toggleLibrary },
        { label: 'Inspector', checked: ed.showInspector ?? true, disabled: !ed.toggleInspector, onSelect: ed.toggleInspector },
        { label: 'Diseños de la interfaz…', disabled: !ed.openLayouts, onSelect: ed.openLayouts },
        'separator',
        { label: 'Historial…', onSelect: () => ed.openPanel('history') },
        { label: 'Tareas…', onSelect: () => ed.openPanel('jobs') },
        { label: 'Abrir Tareas al empezar un proceso largo', checked: ed.autoOpenJobs ?? true, disabled: !ed.toggleAutoOpenJobs, onSelect: ed.toggleAutoOpenJobs },
        { label: 'Perfil de edición…', onSelect: () => ed.openPanel('profile') },
        { label: 'Memoria de estilo…', onSelect: () => ed.openPanel('memory') },
      ],
    },
    {
      id: 'help', label: 'Ayuda',
      items: [
        { label: 'Atajos de teclado…', disabled: !ed.openShortcuts, onSelect: ed.openShortcuts },
        { label: 'Modelos de IA…', onSelect: ed.openModels },
        { label: 'Diagnóstico…', onSelect: app.openDiagnostics },
      ],
    },
  ]
}
