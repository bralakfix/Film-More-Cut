// Atajos de teclado configurables (Fase 11). Cada acción tiene sus teclas de fábrica (las de siempre); el usuario puede
// cambiarlas y solo se guardan los cambios (en el servicio, `shortcuts.json`). Lógica pura: se prueba sin React.

export type ShortcutGroup = 'Edición' | 'Reproducción' | 'Línea de tiempo' | 'Marcadores'

export const SHORTCUT_ACTIONS = [
  { id: 'undo', label: 'Deshacer', group: 'Edición', keys: ['Ctrl+Z'] },
  { id: 'redo', label: 'Rehacer', group: 'Edición', keys: ['Ctrl+Y', 'Ctrl+Mayús+Z'] },
  { id: 'selectAll', label: 'Seleccionar todo', group: 'Edición', keys: ['Ctrl+A'] },
  { id: 'copy', label: 'Copiar', group: 'Edición', keys: ['Ctrl+C'] },
  { id: 'cut', label: 'Cortar', group: 'Edición', keys: ['Ctrl+X'] },
  { id: 'paste', label: 'Pegar', group: 'Edición', keys: ['Ctrl+V'] },
  { id: 'pasteInsert', label: 'Pegar insertando', group: 'Edición', keys: ['Ctrl+Mayús+V'] },
  { id: 'pasteAttributes', label: 'Pegar atributos…', group: 'Edición', keys: ['Ctrl+Alt+V'] },
  { id: 'delete', label: 'Eliminar', group: 'Edición', keys: ['Supr', 'Retroceso'] },
  { id: 'deleteRipple', label: 'Eliminar y cerrar hueco', group: 'Edición', keys: ['Mayús+Supr', 'Mayús+Retroceso'] },
  { id: 'deselect', label: 'Quitar la selección', group: 'Edición', keys: ['Esc'] },
  { id: 'split', label: 'Dividir en el cabezal', group: 'Línea de tiempo', keys: ['S'] },
  { id: 'insertSource', label: 'Insertar el medio elegido', group: 'Línea de tiempo', keys: ['Mayús+I'] },
  { id: 'overwriteSource', label: 'Sobrescribir con el medio elegido', group: 'Línea de tiempo', keys: ['Mayús+O'] },
  { id: 'detachAudio', label: 'Separar audio', group: 'Línea de tiempo', keys: ['Ctrl+Alt+D'] },
  { id: 'link', label: 'Vincular', group: 'Línea de tiempo', keys: ['Ctrl+L'] },
  { id: 'unlink', label: 'Desvincular', group: 'Línea de tiempo', keys: ['Ctrl+Mayús+L'] },
  { id: 'group', label: 'Agrupar', group: 'Línea de tiempo', keys: ['Ctrl+G'] },
  { id: 'ungroup', label: 'Desagrupar', group: 'Línea de tiempo', keys: ['Ctrl+Mayús+G'] },
  { id: 'snap', label: 'Imán', group: 'Línea de tiempo', keys: ['N'] },
  { id: 'zoomIn', label: 'Acercar la línea de tiempo', group: 'Línea de tiempo', keys: ['+', '='] },
  { id: 'zoomOut', label: 'Alejar la línea de tiempo', group: 'Línea de tiempo', keys: ['-'] },
  { id: 'playPause', label: 'Reproducir / pausar', group: 'Reproducción', keys: ['Espacio'] },
  { id: 'frameBack', label: 'Un fotograma atrás', group: 'Reproducción', keys: ['Izquierda'] },
  { id: 'frameForward', label: 'Un fotograma adelante', group: 'Reproducción', keys: ['Derecha'] },
  { id: 'secondBack', label: 'Un segundo atrás', group: 'Reproducción', keys: ['Mayús+Izquierda'] },
  { id: 'secondForward', label: 'Un segundo adelante', group: 'Reproducción', keys: ['Mayús+Derecha'] },
  { id: 'goStart', label: 'Ir al principio', group: 'Reproducción', keys: ['Inicio'] },
  { id: 'goEnd', label: 'Ir al final', group: 'Reproducción', keys: ['Fin'] },
  { id: 'marker', label: 'Añadir marcador', group: 'Marcadores', keys: ['M'] },
  { id: 'editMarker', label: 'Editar el marcador', group: 'Marcadores', keys: ['Mayús+M'] },
  { id: 'nextMarker', label: 'Ir al marcador siguiente', group: 'Marcadores', keys: ['Mayús+Abajo'] },
  { id: 'prevMarker', label: 'Ir al marcador anterior', group: 'Marcadores', keys: ['Mayús+Arriba'] },
] as const satisfies readonly { id: string; label: string; group: ShortcutGroup; keys: readonly string[] }[]

export type ActionId = (typeof SHORTCUT_ACTIONS)[number]['id']
export type Keymap = Record<ActionId, string[]>
/** Acciones que funcionan también fuera de la vista del montaje (p. ej. viendo el medio original). */
export const GLOBAL_ACTIONS: ReadonlySet<ActionId> = new Set(['undo', 'redo'])

/** Herramientas que usan Esc por su cuenta sin ser un diálogo (los diálogos y los campos de texto ya se descartan antes):
 *  la ventana de Tareas (Esc la minimiza) y un arrastre en el visor (Esc lo cancela). Ahí «Quitar la selección» no debe
 *  actuar también (etapa 6 original del plan A–H). */
export const ESCAPE_OWNERS = { inside: '.jobs-dock', active: '.move-layer.dragging' } as const

export function escapeBelongsElsewhere(
  target: { closest?: (selector: string) => unknown } | null,
  doc: { querySelector: (selector: string) => unknown },
): boolean {
  return !!(target?.closest?.(ESCAPE_OWNERS.inside) || doc.querySelector(ESCAPE_OWNERS.active))
}

const NAMED: Record<string, string> = {
  ' ': 'Espacio', Delete: 'Supr', Backspace: 'Retroceso', Escape: 'Esc', Enter: 'Intro', Tab: 'Tab',
  ArrowLeft: 'Izquierda', ArrowRight: 'Derecha', ArrowUp: 'Arriba', ArrowDown: 'Abajo',
  Home: 'Inicio', End: 'Fin', PageUp: 'RePág', PageDown: 'AvPág', Insert: 'Insert',
}
const MODIFIERS = new Set(['Control', 'Shift', 'Alt', 'Meta', 'AltGraph', 'CapsLock'])

/** Combinación de una pulsación: «Ctrl+Alt+Mayús+K». Letras y cifras por su tecla física (no dependen de la
 * distribución del teclado); los signos, por su carácter y sin Mayús (que ya forma parte de escribirlos). */
export function comboOf(e: Pick<KeyboardEvent, 'key' | 'code' | 'ctrlKey' | 'metaKey' | 'altKey' | 'shiftKey'>): string | null {
  if (MODIFIERS.has(e.key)) return null
  let key: string
  let shiftCounts = true
  if (/^Key[A-Z]$/.test(e.code)) key = e.code.slice(3)
  else if (/^Digit[0-9]$/.test(e.code)) key = e.code.slice(5)
  else if (NAMED[e.key]) key = NAMED[e.key]
  else if (/^F([1-9]|1[0-2])$/.test(e.key)) key = e.key
  else if (e.key.length === 1) {
    key = e.key.toUpperCase()
    shiftCounts = false
  } else return null
  const mods: string[] = []
  if (e.ctrlKey || e.metaKey) mods.push('Ctrl')
  if (e.altKey) mods.push('Alt')
  if (e.shiftKey && shiftCounts) mods.push('Mayús')
  return [...mods, key].join('+')
}

/** Como se muestra en menús y ventanas («−» en vez de «-»). */
export const comboLabel = (combo: string): string => combo.replace(/(^|\+)-$/, '$1−')

export function defaultKeymap(): Keymap {
  return Object.fromEntries(SHORTCUT_ACTIONS.map((a) => [a.id, [...a.keys]])) as Keymap
}

/** Teclas de fábrica con los cambios del usuario encima (se ignoran acciones que ya no existen). */
export function resolveKeymap(overrides: Record<string, string[]>): Keymap {
  const map = defaultKeymap()
  for (const [id, keys] of Object.entries(overrides)) if (id in map) map[id as ActionId] = [...keys]
  return map
}

/** Lo que hay que guardar: solo las acciones cuyas teclas no son las de fábrica. */
export function overridesOf(map: Keymap): Record<string, string[]> {
  const base = defaultKeymap()
  return Object.fromEntries(Object.entries(map).filter(([id, keys]) => keys.join('|') !== base[id as ActionId].join('|')))
}

export function actionFor(map: Keymap, combo: string): ActionId | null {
  for (const [id, keys] of Object.entries(map)) if (keys.includes(combo)) return id as ActionId
  return null
}

/** Asigna `combo` a la acción (además de las que ya tenga) y se lo quita a la que lo tuviera. Devuelve el mapa nuevo y
 * la acción que lo perdió (o null). */
export function assign(map: Keymap, id: ActionId, combo: string): { map: Keymap; taken: ActionId | null } {
  const taken = actionFor(map, combo)
  const next = { ...map }
  if (taken && taken !== id) next[taken] = next[taken].filter((k) => k !== combo)
  if (!next[id].includes(combo)) next[id] = [...next[id], combo].slice(-4)
  return { map: next, taken: taken && taken !== id ? taken : null }
}

/** Teclas que no conviene asignar: Ctrl+W o Alt+F4 cierran la ventana y las cifras sueltas cambian de cámara en la
 * multicámara. */
export function comboWarning(combo: string): string | null {
  if (/^[1-9]$/.test(combo)) return 'Las cifras del 1 al 9 también cambian de cámara cuando la multicámara está a la vista.'
  if (combo === 'Ctrl+W' || combo === 'Alt+F4' || combo === 'Ctrl+Q') return 'Esa combinación puede cerrar la ventana.'
  if (combo === 'Tab' || combo === 'Intro') return 'Esa tecla se usa para moverse por los controles.'
  return null
}

export const labelOf = (id: ActionId): string => SHORTCUT_ACTIONS.find((a) => a.id === id)?.label ?? id
