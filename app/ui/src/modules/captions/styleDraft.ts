// Estilo de subtítulos en borrador (etapa 8 original del plan A–H, F): se prueba en la vista previa del panel sin tocar
// el proyecto, y «Aplicar» lo guarda en una sola operación `caption.style`. Lógica pura: sin peticiones ni React.
import type { CaptionStyle } from '../../api/types'

export type StyleKey = keyof CaptionStyle

/** Un campo que cambió en el proyecto Y en el borrador, con valores distintos: hay que elegir cuál se queda. */
export interface StyleConflict {
  key: StyleKey
  /** El valor de cuando empezó el borrador. */
  was: unknown
  /** El que tiene ahora el proyecto (deshacer, arrastrar en el visor…). */
  project: unknown
  /** El del borrador. */
  draft: unknown
}

export interface StyleDraft {
  /** El estilo del proyecto sobre el que se hizo el borrador (se actualiza al reconciliar). */
  base: CaptionStyle
  /** El estilo completo del borrador: lo que enseña la vista previa. */
  values: CaptionStyle
  /** Se eligió un estilo guardado: «Aplicar» sustituye el estilo entero (como hasta ahora al elegir uno). */
  replace: boolean
  /** Cambios del proyecto que chocan con el borrador; mientras haya alguno no se puede aplicar. */
  conflicts: StyleConflict[]
  /** El estilo del proyecto con el que chocan los conflictos (la base nueva cuando se resuelvan). */
  pendingBase: CaptionStyle | null
}

/** Nombre y preset no cuentan como cambio de aspecto (igual que `styleDiffers`). */
const COSMETIC = new Set<string>(['name', 'preset'])

const keysOf = (s: CaptionStyle) => Object.keys(s) as StyleKey[]

/** Los colores, en mayúsculas como los guarda el servidor (`normalize_style`): así «#ff0000» y «#FF0000» no cuentan
 *  como valores distintos al comparar con el estilo del proyecto. */
const canon = <T>(value: T): T => (typeof value === 'string' && /^#[0-9a-f]{6}$/i.test(value) ? (value.toUpperCase() as T) : value)
const canonStyle = (s: CaptionStyle): CaptionStyle => Object.fromEntries(Object.entries(s).map(([k, v]) => [k, canon(v)])) as unknown as CaptionStyle

export function createDraft(base: CaptionStyle): StyleDraft {
  const b = canonStyle(base)
  return { base: b, values: { ...b }, replace: false, conflicts: [], pendingBase: null }
}

export function setField<K extends StyleKey>(d: StyleDraft, key: K, value: CaptionStyle[K]): StyleDraft {
  const v = canon(value)
  if (d.values[key] === v) return d
  return { ...d, values: { ...d.values, [key]: v } }
}

/** Elegir un estilo guardado: el borrador pasa a ser ese estilo entero. */
export function choosePreset(d: StyleDraft, preset: CaptionStyle): StyleDraft {
  return { ...d, values: canonStyle({ ...d.base, ...preset }), replace: true }
}

/** Campos en los que el borrador difiere de su base (incluidos nombre y preset). */
export function changedKeys(d: StyleDraft): StyleKey[] {
  return keysOf(d.values).filter((k) => d.values[k] !== d.base[k])
}

/** ¿Hay algo que aplicar? Cuentan los cambios de aspecto y pasar a otro estilo guardado (elegirlo, o guardar el
 *  borrador como estilo propio); un nombre distinto solo, no. */
export function isDirty(d: StyleDraft): boolean {
  return changedKeys(d).some((k) => !COSMETIC.has(k)) || d.values.preset !== d.base.preset
}

/** Lo que se envía a `POST /api/project/captions/style` al pulsar «Aplicar», o null si no se puede (sin cambios o con
 *  conflictos sin resolver). Con un estilo guardado, el estilo entero; si no, solo los campos cambiados. */
export function applyPayload(d: StyleDraft): { style: Partial<CaptionStyle>; replace: boolean } | null {
  if (d.conflicts.length || !isDirty(d)) return null
  if (d.replace) return { style: { ...d.values }, replace: true }
  return { style: Object.fromEntries(changedKeys(d).map((k) => [k, d.values[k]])) as Partial<CaptionStyle>, replace: false }
}

/** El estilo del proyecto cambió mientras había un borrador (Ctrl+Z, arrastrar el subtítulo en el visor, otra
 *  ventana…). Los campos que solo cambió el proyecto se toman del proyecto; los que solo cambió el borrador se quedan
 *  como en el borrador; si los dos cambiaron el mismo campo a valores distintos, es un conflicto y el borrador no se
 *  toca hasta resolverlo. Nunca se pierde ni se sobrescribe nada en silencio. */
export function rebase(d: StyleDraft, incoming: CaptionStyle): StyleDraft {
  const project = canonStyle(incoming)
  const last = d.pendingBase ?? d.base
  if (keysOf(project).every((k) => project[k] === last[k])) return d // nada nuevo desde la última vez
  const external = keysOf(project).filter((k) => project[k] !== d.base[k])
  const mine = new Set(changedKeys(d))
  const conflicts: StyleConflict[] = external
    .filter((k) => mine.has(k) && !COSMETIC.has(k) && project[k] !== d.values[k])
    .map((k) => ({ key: k, was: d.base[k], project: project[k], draft: d.values[k] }))
  if (conflicts.length) return { ...d, conflicts, pendingBase: { ...project } }
  return reconcile(d, project, new Set())
}

/** Base nueva = `project`; el borrador conserva sus campos cambiados salvo los de `takeProject`. */
function reconcile(d: StyleDraft, project: CaptionStyle, takeProject: Set<StyleKey>): StyleDraft {
  const values = { ...project }
  for (const k of changedKeys(d)) if (!takeProject.has(k)) (values as Record<string, unknown>)[k] = d.values[k]
  return { base: { ...project }, values, replace: d.replace, conflicts: [], pendingBase: null }
}

/** Peticiones de la vista previa mientras se arrastra un control: como mucho una en curso; las que llegan mientras
 *  tanto se quedan en una sola pendiente (la última), y la respuesta de una petición vieja nunca pisa a una nueva. */
export function latestOnly<A, R>(run: (arg: A) => Promise<R>, onResult: (result: R, arg: A) => void, onError: (e: unknown) => void) {
  let busy = false
  let queued: { arg: A } | null = null
  let seq = 0
  const go = async (arg: A): Promise<void> => {
    busy = true
    const mine = ++seq
    try {
      const result = await run(arg)
      if (mine === seq && !queued) onResult(result, arg) // si ya hay otra pedida, esta respuesta está vieja
    } catch (e) {
      if (mine === seq && !queued) onError(e)
    } finally {
      busy = false
      if (queued) {
        const next = queued.arg
        queued = null
        void go(next)
      }
    }
  }
  return {
    request(arg: A): void {
      if (busy) queued = { arg }
      else void go(arg)
    },
    /** Al desmontar: lo que esté en curso ya no se entrega. */
    cancel(): void {
      queued = null
      seq++
    },
  }
}

/** Resolver los conflictos: «borrador» se queda con lo del borrador en esos campos; «proyecto», con lo del proyecto. */
export function resolveConflicts(d: StyleDraft, keep: 'draft' | 'project'): StyleDraft {
  if (!d.pendingBase) return d
  return reconcile(d, d.pendingBase, keep === 'project' ? new Set(d.conflicts.map((c) => c.key)) : new Set())
}
