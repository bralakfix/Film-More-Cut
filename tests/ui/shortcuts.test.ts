import { describe, expect, it } from 'vitest'
import {
  SHORTCUT_ACTIONS, actionFor, assign, comboLabel, comboOf, comboWarning, defaultKeymap, overridesOf, resolveKeymap,
} from '../../app/ui/src/modules/editor/shortcuts'

const ev = (key: string, code: string, mods: Partial<Record<'ctrlKey' | 'metaKey' | 'altKey' | 'shiftKey', boolean>> = {}) =>
  ({ key, code, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...mods })

describe('atajos de teclado', () => {
  it('lee las combinaciones como las escribe el usuario', () => {
    expect(comboOf(ev('z', 'KeyZ', { ctrlKey: true }))).toBe('Ctrl+Z')
    expect(comboOf(ev('Z', 'KeyZ', { ctrlKey: true, shiftKey: true }))).toBe('Ctrl+Mayús+Z')
    expect(comboOf(ev('я', 'KeyS'))).toBe('S') // otra distribución: cuenta la tecla física
    expect(comboOf(ev(' ', 'Space'))).toBe('Espacio')
    expect(comboOf(ev('Delete', 'Delete', { shiftKey: true }))).toBe('Mayús+Supr')
    expect(comboOf(ev('ArrowLeft', 'ArrowLeft', { shiftKey: true }))).toBe('Mayús+Izquierda')
    expect(comboOf(ev('+', 'Equal', { shiftKey: true }))).toBe('+') // Mayús ya forma parte de escribir «+»
    expect(comboOf(ev('ñ', 'Semicolon'))).toBe('Ñ')
    expect(comboOf(ev('F5', 'F5', { altKey: true }))).toBe('Alt+F5')
    expect(comboOf(ev('Shift', 'ShiftLeft', { shiftKey: true }))).toBeNull() // solo un modificador
    expect(comboLabel('-')).toBe('−')
    expect(comboLabel('Ctrl+-')).toBe('Ctrl+−')
  })

  it('las teclas de fábrica son las de siempre y no se repiten', () => {
    const map = defaultKeymap()
    expect(actionFor(map, 'Ctrl+Z')).toBe('undo')
    expect(actionFor(map, 'Ctrl+Mayús+Z')).toBe('redo')
    expect(actionFor(map, 'Mayús+Retroceso')).toBe('deleteRipple')
    expect(actionFor(map, 'Q')).toBeNull()
    const all = SHORTCUT_ACTIONS.flatMap((a) => a.keys)
    expect(new Set(all).size).toBe(all.length)
  })

  it('asignar una tecla ocupada se la quita a la otra acción y solo se guardan los cambios', () => {
    const { map, taken } = assign(defaultKeymap(), 'marker', 'S')
    expect(taken).toBe('split')
    expect(map.split).toEqual([])
    expect(map.marker).toEqual(['M', 'S'])
    expect(overridesOf(map)).toEqual({ split: [], marker: ['M', 'S'] })
    const again = resolveKeymap({ ...overridesOf(map), accionVieja: ['X'] }) // lo que ya no existe se ignora
    expect(again.marker).toEqual(['M', 'S'])
    expect('accionVieja' in again).toBe(false)
    expect(assign(map, 'marker', 'S').taken).toBeNull() // ya era suya
  })

  it('avisa de las teclas delicadas', () => {
    expect(comboWarning('3')).toContain('cámara')
    expect(comboWarning('Ctrl+W')).toContain('cerrar')
    expect(comboWarning('K')).toBeNull()
  })
})
