import { describe, expect, it } from 'vitest'
import type { CaptionStyle } from '../../app/ui/src/api/types'
import {
  applyPayload, changedKeys, choosePreset, createDraft, isDirty, latestOnly, rebase, resolveConflicts, setField,
} from '../../app/ui/src/modules/captions/styleDraft'

const base: CaptionStyle = {
  preset: 'clasico', name: 'Clásico', font: 'Montserrat', bold: true, italic: false, uppercase: false, size: 5.2,
  color: '#FFFFFF', highlight_color: '#FFD400', highlight_scale: 1, outline_color: '#000000', outline: 0.14, shadow: 0,
  shadow_color: '#000000', box: false, box_color: '#000000', box_opacity: 0.6, position: 'bottom', pos_x: 0.5, pos_y: 0.9,
  margin_v: 8, margin_h: 8, safe_area: 5, mode: 'conventional', max_chars: 42, max_lines: 2, animation_in: 'none',
  animation_out: 'none', speaker_names: false,
}

describe('borrador del estilo de subtítulos', () => {
  it('empieza igual que el proyecto, sin cambios ni nada que aplicar', () => {
    const d = createDraft(base)
    expect(d.values).toEqual(base)
    expect(d.values).not.toBe(base) // copia: el borrador nunca toca el estilo del proyecto
    expect(isDirty(d)).toBe(false)
    expect(applyPayload(d)).toBeNull()
  })

  it('cambiar campos solo cambia el borrador y se aplica solo lo cambiado', () => {
    let d = createDraft(base)
    d = setField(d, 'size', 7)
    d = setField(d, 'shadow_color', '#336699')
    expect(base.size).toBe(5.2)
    expect(changedKeys(d).sort()).toEqual(['shadow_color', 'size'])
    expect(isDirty(d)).toBe(true)
    expect(applyPayload(d)).toEqual({ style: { size: 7, shadow_color: '#336699' }, replace: false })
  })

  it('volver al valor original deja de contar como cambio', () => {
    let d = setField(createDraft(base), 'size', 7)
    d = setField(d, 'size', 5.2)
    expect(isDirty(d)).toBe(false)
    expect(applyPayload(d)).toBeNull()
  })

  it('cancelar es empezar de nuevo desde el proyecto', () => {
    const d = setField(createDraft(base), 'font', 'Anton')
    const cancelled = createDraft(base)
    expect(cancelled.values).toEqual(base)
    expect(d.values.font).toBe('Anton')
  })

  it('elegir un estilo guardado sustituye el estilo entero al aplicar', () => {
    const preset = { ...base, preset: 'creador', name: 'Creador', mode: 'highlight' as const, uppercase: true, size: 6.5 }
    const d = choosePreset(createDraft(base), preset)
    expect(isDirty(d)).toBe(true)
    expect(applyPayload(d)).toEqual({ style: preset, replace: true })
    // Retocar después del estilo guardado sigue sustituyendo el estilo entero, con el retoque.
    const tuned = setField(d, 'size', 8)
    expect(applyPayload(tuned)).toEqual({ style: { ...preset, size: 8 }, replace: true })
  })

  it('un nombre distinto solo no es un cambio; pasar a otro estilo guardado sí', () => {
    expect(isDirty(setField(createDraft(base), 'name', 'Otro'))).toBe(false)
    // «Guardar este estilo» enlaza el borrador con el estilo nuevo; se lleva al proyecto al aplicar, no antes.
    const saved = setField(setField(createDraft(base), 'preset', 'mi-estilo'), 'name', 'Mi estilo')
    expect(isDirty(saved)).toBe(true)
    expect(applyPayload(saved)).toEqual({ style: { preset: 'mi-estilo', name: 'Mi estilo' }, replace: false })
  })
})

describe('cambios del proyecto con un borrador abierto', () => {
  it('sin cambios en el proyecto, nada que hacer', () => {
    const d = setField(createDraft(base), 'size', 7)
    expect(rebase(d, { ...base })).toBe(d)
  })

  it('campos independientes: se toma lo del proyecto y se conserva lo del borrador', () => {
    const d = setField(createDraft(base), 'size', 7)
    // Arrastrar el subtítulo en el visor cambia posición y punto; el borrador solo tocó el tamaño.
    const project = { ...base, position: 'custom' as const, pos_x: 0.3, pos_y: 0.7 }
    const r = rebase(d, project)
    expect(r.conflicts).toEqual([])
    expect(r.base).toEqual(project)
    expect(r.values).toEqual({ ...project, size: 7 })
    // Al aplicar ya no se enviaría la posición vieja: solo el tamaño.
    expect(applyPayload(r)).toEqual({ style: { size: 7 }, replace: false })
  })

  it('el mismo campo con el mismo valor no es un conflicto', () => {
    const d = setField(createDraft(base), 'size', 7)
    const r = rebase(d, { ...base, size: 7 })
    expect(r.conflicts).toEqual([])
    expect(isDirty(r)).toBe(false) // el proyecto ya tiene lo que pedía el borrador
  })

  it('el mismo campo con valores distintos es un conflicto: no se aplica ni se pierde nada', () => {
    const d = setField(setField(createDraft(base), 'size', 7), 'color', '#FF0000')
    const project = { ...base, size: 4, margin_v: 12 } // p. ej. Ctrl+Z de un cambio anterior
    const r = rebase(d, project)
    expect(r.conflicts).toEqual([{ key: 'size', was: 5.2, project: 4, draft: 7 }])
    expect(r.values).toEqual(d.values) // el borrador queda intacto
    expect(applyPayload(r)).toBeNull() // no se puede aplicar con datos viejos
    // Quedarse con el borrador: base nueva, tamaño del borrador, margen del proyecto.
    const mine = resolveConflicts(r, 'draft')
    expect(mine.conflicts).toEqual([])
    expect(mine.values).toEqual({ ...project, size: 7, color: '#FF0000' })
    expect(applyPayload(mine)).toEqual({ style: { size: 7, color: '#FF0000' }, replace: false })
    // Quedarse con el proyecto en los campos en conflicto (el resto del borrador se conserva).
    const theirs = resolveConflicts(r, 'project')
    expect(theirs.values).toEqual({ ...project, color: '#FF0000' })
    expect(applyPayload(theirs)).toEqual({ style: { color: '#FF0000' }, replace: false })
  })

  it('si llega otro cambio con un conflicto pendiente, se recalcula desde la base original', () => {
    const d = setField(createDraft(base), 'size', 7)
    const r1 = rebase(d, { ...base, size: 4 })
    expect(r1.conflicts).toHaveLength(1)
    // Rehacer devuelve el proyecto a como estaba: ya no hay conflicto.
    const r2 = rebase(r1, { ...base })
    expect(r2.conflicts).toEqual([])
    expect(r2.values.size).toBe(7)
    expect(applyPayload(r2)).toEqual({ style: { size: 7 }, replace: false })
  })

  it('tras «Aplicar», el borrador se queda igual hasta que llega el estilo del proyecto (caso visto en la prueba)', () => {
    let d = createDraft(base)
    for (const [k, v] of [['size', 8], ['shadow', 0.2], ['shadow_color', '#3366FF'], ['margin_v', 15]] as const) d = setField(d, k, v)
    const sent = applyPayload(d)
    expect(sent).toEqual({ style: { size: 8, shadow: 0.2, shadow_color: '#3366FF', margin_v: 15 }, replace: false })
    // 1) Llega el estilo aplicado: el borrador queda limpio y su base es la del proyecto.
    const applied = rebase(d, { ...base, ...sent!.style })
    expect(isDirty(applied)).toBe(false)
    expect(applied.base).toEqual({ ...base, ...sent!.style })
    // 2) En cambio, si el proyecto se deshizo antes de que llegara (Ctrl+Z), el borrador sigue con TODOS sus cambios
    //    pendientes: el siguiente «Aplicar» vuelve a enviarlos todos, no solo parte.
    const undone = rebase(d, { ...base })
    expect(applyPayload(undone)).toEqual(sent)
  })

  it('los colores se comparan como los guarda el servidor (en mayúsculas)', () => {
    const d = setField(createDraft(base), 'color', '#ff0000')
    expect(d.values.color).toBe('#FF0000')
    const r = rebase(d, { ...base, color: '#FF0000' })
    expect(r.conflicts).toEqual([])
    expect(isDirty(r)).toBe(false)
  })

  it('con un estilo guardado elegido, lo que cambió fuera y el estilo no toca se toma del proyecto', () => {
    const preset = { ...base, preset: 'creador', name: 'Creador', size: 6.5 }
    const d = choosePreset(createDraft(base), preset)
    const project = { ...base, pos_x: 0.2, position: 'custom' as const }
    const r = rebase(d, project)
    expect(r.conflicts).toEqual([])
    expect(applyPayload(r)).toEqual({ style: { ...project, preset: 'creador', name: 'Creador', size: 6.5 }, replace: true })
  })
})

describe('peticiones de la vista previa: siempre gana la última', () => {
  /** Peticiones que se resuelven a mano, en el orden que se quiera. */
  const manual = () => {
    const calls: { arg: number; resolve: (v: string) => void; reject: (e: unknown) => void }[] = []
    const run = (arg: number) => new Promise<string>((resolve, reject) => calls.push({ arg, resolve, reject }))
    return { calls, run }
  }
  const flush = () => new Promise((r) => setTimeout(r, 0))

  it('como mucho una en curso; las de mientras se quedan en una sola pendiente, la última', async () => {
    const { calls, run } = manual()
    const got: string[] = []
    const q = latestOnly(run, (r) => got.push(r), () => got.push('error'))
    for (let i = 1; i <= 50; i++) q.request(i) // arrastrar un control: 50 cambios seguidos
    expect(calls.map((c) => c.arg)).toEqual([1])
    calls[0].resolve('r1')
    await flush()
    // La respuesta de la 1 no se entrega (ya había otra pedida) y se pide solo la última (50).
    expect(got).toEqual([])
    expect(calls.map((c) => c.arg)).toEqual([1, 50])
    calls[1].resolve('r50')
    await flush()
    expect(got).toEqual(['r50'])
  })

  it('una sola petición se entrega; los errores también, salvo si ya están viejos', async () => {
    const { calls, run } = manual()
    const got: string[] = []
    const q = latestOnly(run, (r) => got.push(r), (e) => got.push(`error ${String(e)}`))
    q.request(1)
    calls[0].reject('caído')
    await flush()
    expect(got).toEqual(['error caído'])
    q.request(2)
    q.request(3)
    calls[1].reject('viejo')
    await flush()
    expect(got).toEqual(['error caído']) // el error de la 2 no se ve: ya se había pedido la 3
    calls[2].resolve('r3')
    await flush()
    expect(got).toEqual(['error caído', 'r3'])
  })

  it('al cancelar (desmontar la vista previa) no se entrega nada más', async () => {
    const { calls, run } = manual()
    const got: string[] = []
    const q = latestOnly(run, (r) => got.push(r), () => got.push('error'))
    q.request(1)
    q.request(2)
    q.cancel()
    calls[0].resolve('r1')
    await flush()
    expect(got).toEqual([])
    expect(calls).toHaveLength(1) // la pendiente se descarta
  })
})
