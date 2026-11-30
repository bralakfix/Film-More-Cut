import { describe, expect, it, vi } from 'vitest'
import { ago, autosaveMenu, autosaveTitle, INTERVALS, type AutosaveStatus } from '../../app/ui/src/modules/projects/autosave'
import type { MenuItem } from '../../app/ui/src/shared/ContextMenu'

const NOW = Date.parse('2026-10-29T12:00:00Z')
const status = (over: Partial<AutosaveStatus> = {}): AutosaveStatus => ({
  enabled: true, minutes: 5, kept: 12, folder: 'D:\\backups\\p\\automaticas', copies: 3,
  last_copy: { path: 'D:\\backups\\p\\automaticas\\a.vedit', at: '2026-10-29T11:57:00Z' }, error: null, ...over,
})

describe('copias automáticas (guardado automático)', () => {
  it('dice hace cuánto fue la última copia', () => {
    expect(ago('2026-10-29T11:59:30Z', NOW)).toBe('hace menos de un minuto')
    expect(ago('2026-10-29T11:57:00Z', NOW)).toBe('hace 3 min')
    expect(ago('2026-10-29T09:00:00Z', NOW)).toBe('hace 3 h')
    expect(ago('2026-10-25T12:00:00Z', NOW)).toBe('hace 4 días')
  })

  it('el texto de ayuda explica el estado, la última copia y que el proyecto ya se guarda solo', () => {
    const on = autosaveTitle(status(), NOW)
    expect(on).toContain('una cada 5 min si hay cambios')
    expect(on).toContain('Última copia: hace 3 min.')
    expect(on).toContain('se guarda solo con cada cambio')
    const off = autosaveTitle(status({ enabled: false, last_copy: null, copies: 0 }), NOW)
    expect(off).toContain('desactivadas. Clic para activarlas')
    expect(off).toContain('Aún no hay copias')
    expect(autosaveTitle(status({ error: 'No se pudo guardar la copia automática: disco lleno' }), NOW)).toContain('disco lleno')
  })

  it('el menú marca el intervalo actual y llama a cada acción', () => {
    const a = { setMinutes: vi.fn(), copyNow: vi.fn(), reveal: vi.fn() }
    const items = autosaveMenu(status({ minutes: 10 }), a).filter((i): i is MenuItem => i !== 'separator')
    expect(items.map((i) => i.label)).toEqual([...INTERVALS.map((m) => `Cada ${m} minutos`), 'Hacer una copia ahora', 'Abrir la carpeta de copias'])
    expect(items.filter((i) => i.checked).map((i) => i.label)).toEqual(['Cada 10 minutos'])
    items[0].onSelect!()
    expect(a.setMinutes).toHaveBeenCalledWith(2)
    items.find((i) => i.label === 'Hacer una copia ahora')!.onSelect!()
    expect(a.copyNow).toHaveBeenCalled()
  })

  it('«Abrir la carpeta» solo si hay copias y el programa puede abrirla (en el navegador no)', () => {
    const open = (s: AutosaveStatus, reveal: (() => void) | null) =>
      (autosaveMenu(s, { setMinutes: vi.fn(), copyNow: vi.fn(), reveal }).at(-1) as MenuItem).disabled
    expect(open(status(), vi.fn())).toBe(false)
    expect(open(status(), null)).toBe(true)
    expect(open(status({ copies: 0, last_copy: null }), vi.fn())).toBe(true)
  })
})
