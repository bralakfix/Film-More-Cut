// Clips compuestos en el visor (secuencias anidadas, Fase 11). La exportación renderiza cada secuencia a un intermedio y
// aplica los ajustes del compuesto al conjunto; el visor, en cambio, «despliega» cada compuesto en sus clips, colocados en
// el tiempo del montaje, en pistas propias justo encima de la pista del compuesto. La posición, la escala, el giro y la
// opacidad del compuesto se componen con los de cada clip de dentro (mismo resultado). Lo que no se puede repartir así
// (color, efectos, máscara, recorte, volteo, modo de fusión, fundidos, keyframes del compuesto…) no se ve: el montaje
// queda marcado como aproximado y la vista previa renderizada lo muestra tal cual. Lógica pura.
import type { Clip, ProjectDocument, Track } from '../api/types'

export type Sequence = NonNullable<ProjectDocument['sequences']>[number]

export interface PreviewMontage {
  tracks: Track[]
  /** Algún clip compuesto tiene ajustes que el visor no puede mostrar exactos. */
  approximate: boolean
}

const MAX_DEPTH = 4
/** Ajustes del compuesto que el visor reparte exactamente entre sus clips. */
const SPREAD = new Set(['x', 'y', 'scale', 'rotation', 'opacity', 'volume_db', 'mute_audio'])
const MOVES = ['x', 'y', 'scale', 'rotation', 'zoom', 'focus_x', 'focus_y'] as const

type Params = Record<string, unknown>
const num = (p: Params, key: string, fallback: number) => (typeof p[key] === 'number' ? (p[key] as number) : fallback)
const setParam = (p: Params, key: string, value: unknown) => {
  if (value === undefined) delete p[key]
  else p[key] = value
}

/** Montaje que ve el visor: los clips compuestos sustituidos por sus clips (también los anidados dentro). */
export function expandCompounds(tracks: Track[], sequences: Sequence[], canvas: { width: number; height: number }, depth = 0): PreviewMontage {
  if (!tracks.some((t) => t.clips.some((c) => c.sequence))) return { tracks, approximate: false }
  const byId = new Map(sequences.map((s) => [s.id, s]))
  const out: Track[] = []
  let approximate = false
  for (const track of tracks) {
    const compounds = track.clips.filter((c) => c.sequence)
    for (const compound of compounds) {
      const seq = byId.get(compound.sequence!)
      if (!seq || depth >= MAX_DEPTH) continue
      const inner = expandCompounds(seq.tracks, sequences, canvas, depth + 1)
      approximate ||= inner.approximate
      const anySolo = inner.tracks.some((t) => t.solo)
      for (const it of inner.tracks) {
        const mapped = it.clips.flatMap((c) => placeClip(c, compound, canvas))
        approximate ||= mapped.some((m) => m.approximate)
        out.push({
          ...it,
          id: `${track.id}~${compound.id}~${it.id}`,
          locked: true,
          solo: track.solo,
          hidden: !!(track.hidden || it.hidden),
          muted: !!(track.muted || it.muted || (anySolo && !it.solo)),
          volume_db: (track.volume_db ?? 0) + (it.volume_db ?? 0),
          clips: mapped.map((m) => m.clip),
        })
      }
      approximate ||= !spreadable(compound)
    }
    out.push(compounds.length ? { ...track, clips: track.clips.filter((c) => !c.sequence) } : track)
  }
  return { tracks: out, approximate }
}

/** ¿Se pueden repartir exactamente los ajustes del compuesto entre sus clips? */
function spreadable(compound: Clip): boolean {
  const params = (compound.params ?? {}) as Params
  const extra = Object.entries(params).some(([k, v]) => !SPREAD.has(k) && v !== null && v !== undefined && !(Array.isArray(v) && !v.length))
  const speed = compound.speed ? compound.speed.num / compound.speed.den : 1
  return !extra && !compound.transition && !Object.keys(compound.automation ?? {}).length && speed > 0
}

/** Un clip de dentro en el tiempo del montaje (recortado al tramo que muestra el compuesto) y con los ajustes del grupo. */
export function placeClip(inner: Clip, compound: Clip, canvas: { width: number; height: number }): { clip: Clip; approximate: boolean }[] {
  const k = compound.speed && compound.speed.num > 0 ? compound.speed.num / compound.speed.den : 1
  const lo = compound.source_in ?? 0
  const hi = lo + compound.duration * k
  const s = inner.timeline_start
  const e = s + inner.duration
  const a = Math.max(s, lo)
  const b = Math.min(e, hi)
  if (b <= a) return []
  const innerSpeed = inner.speed ?? { num: 1, den: 1 }
  const clip: Clip = {
    ...inner,
    id: `${compound.id}~${inner.id}`,
    timeline_start: compound.timeline_start + Math.round((a - lo) / k),
    duration: Math.max(1, Math.round((b - a) / k)),
    source_in: (inner.source_in ?? 0) + Math.round((a - s) * (innerSpeed.num / innerSpeed.den)),
    params: { ...((inner.params ?? {}) as Params) },
  }
  if (k !== 1) clip.speed = { num: Math.round(innerSpeed.num * k * 1000), den: innerSpeed.den * 1000 }
  for (const key of ['link', 'group'] as const) if (inner[key]) clip[key] = `${compound.id}~${inner[key]}`
  delete clip.ramp
  const p = clip.params as Params
  if (a > s) {
    delete clip.transition
    delete p.fade_in
  }
  if (b < e) delete p.fade_out
  for (const key of ['fade_in', 'fade_out']) if (typeof p[key] === 'number') p[key] = Math.round((p[key] as number) / k)
  if (inner.automation) {
    const shift = a - s
    clip.automation = Object.fromEntries(
      Object.entries(inner.automation as Record<string, { t: number }[]>).map(([param, pts]) => [
        param, pts.map((pt) => ({ ...pt, t: Math.round((pt.t - shift) / k) })),
      ]),
    ) as Clip['automation']
  }
  // Un modo de fusión dentro de un compuesto se exporta como «normal» (el intermedio no tiene nada debajo); el visor lo mezcla.
  const exact = applyGroup(clip, compound, canvas) && !p.blend_mode
  return [{ clip, approximate: !exact }]
}

/** Compone los ajustes del compuesto con los del clip: P' = P + R·s·Pc (posición), s·sc, r + rc, opacidad × opacidad. Devuelve
 *  false si el resultado no es exacto: el clip gira o escala alrededor de otro punto, anima lo que el grupo cambia, o puede
 *  salirse del cuadro (al exportar, la secuencia se compone en un lienzo del tamaño del cuadro y lo que sobresale se pierde
 *  antes de mover o escalar el compuesto; el visor no recorta). */
function applyGroup(clip: Clip, compound: Clip, canvas: { width: number; height: number }): boolean {
  const g = (compound.params ?? {}) as Params
  const p = clip.params as Params
  const auto = (clip.automation ?? {}) as Record<string, unknown[] | undefined>
  let exact = true
  const gx = num(g, 'x', 0), gy = num(g, 'y', 0), gs = num(g, 'scale', 1), gr = num(g, 'rotation', 0)
  if (gx !== 0 || gy !== 0 || gs !== 1 || gr !== 0) {
    if (num(p, 'anchor_x', 0.5) !== 0.5 || num(p, 'anchor_y', 0.5) !== 0.5 || MOVES.some((m) => auto[m]?.length)) exact = false
    const inside = num(p, 'x', 0) === 0 && num(p, 'y', 0) === 0 && num(p, 'scale', 1) <= 1 && num(p, 'rotation', 0) === 0
    if (!inside) exact = false
    const rad = (gr * Math.PI) / 180
    const X = num(p, 'x', 0) * canvas.width
    const Y = num(p, 'y', 0) * canvas.height
    const rx = Math.cos(rad) * X - Math.sin(rad) * Y
    const ry = Math.sin(rad) * X + Math.cos(rad) * Y
    setParam(p, 'x', gx + (gs * rx) / canvas.width)
    setParam(p, 'y', gy + (gs * ry) / canvas.height)
    setParam(p, 'scale', gs * num(p, 'scale', 1))
    setParam(p, 'rotation', gr + num(p, 'rotation', 0))
  }
  const go = num(g, 'opacity', 1)
  if (go !== 1) {
    if (auto.opacity?.length) exact = false
    setParam(p, 'opacity', go * num(p, 'opacity', 1))
  }
  const gv = num(g, 'volume_db', 0)
  if (gv !== 0) {
    if (auto.volume_db?.length) exact = false
    setParam(p, 'volume_db', gv + num(p, 'volume_db', 0))
  }
  if (g.mute_audio === true) p.mute_audio = true
  return exact
}
