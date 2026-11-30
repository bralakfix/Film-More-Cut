// Biblioteca de recursos (etapa R3-2 del plan): qué tarjetas hay en cada pestaña, la búsqueda y qué
// operación de edición hace cada recurso al añadirlo o soltarlo. Sin React, para probarlo suelto.
import type { Clip, ColorParams, ColorPreset, MediaItem, PluginInfo, Track } from '../../api/types'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'

export type ResourceTab = 'media' | 'audio' | 'text' | 'stickers' | 'effects' | 'transitions' | 'filters' | 'animations' | 'captions'
export type ResourceKind = 'template' | 'effect' | 'transition' | 'color' | 'animation'
export type AnimationSlot = 'in' | 'out' | 'loop'

export const RESOURCE_TABS: ResourceTab[] = ['media', 'audio', 'text', 'stickers', 'effects', 'transitions', 'filters', 'animations', 'captions']
export const RESOURCE_LABELS: Record<ResourceTab, string> = {
  media: 'Medios', audio: 'Audio', text: 'Texto', stickers: 'Stickers', effects: 'Efectos', transitions: 'Transiciones',
  filters: 'Filtros', animations: 'Animaciones', captions: 'Subtítulos',
}
export const SLOT_LABELS: Record<AnimationSlot, string> = { in: 'Entrada', out: 'Salida', loop: 'Bucle' }
/** Tipo de arrastre de un recurso (la línea de tiempo lo reconoce aparte de los medios). */
export const RESOURCE_MIME = 'application/x-vedit-resource'

export interface AnimationPreset {
  id: string
  name: string
  description?: string
  kind: AnimationSlot
  default_duration: number
  tracks: Record<string, { u: number; v: number; ease?: string }[]>
}

export interface Resource {
  key: string
  tab: ResourceTab
  kind: ResourceKind
  /** Id del plugin, del preset de color o del preset de animación. */
  ref: string
  name: string
  description: string
  /** Aviso corto en la tarjeta (p. ej. «Vista previa aproximada»). */
  badge?: string
  /** URL de la vista previa animada de la tarjeta, si la hay. */
  card?: string
  slot?: AnimationSlot
  color?: ColorParams
  animation?: AnimationPreset
}

// Plantillas de gráficos que son más «pegatina» que texto (las de texto son el resto).
const STICKER_IDS = new Set(['builtin.graphics.arrow', 'builtin.graphics.badge', 'builtin.graphics.box', 'builtin.graphics.circle',
  'builtin.graphics.line', 'builtin.graphics.highlight'])

export function isSticker(pluginId: string): boolean {
  return STICKER_IDS.has(pluginId) || /\.sticker-/.test(pluginId)
}

const PREVIEW_BADGE: Record<string, string> = { approximate: 'Vista previa aproximada', none: 'Solo al exportar' }

/** Todas las tarjetas, por pestaña (salvo medios, audio y subtítulos, que tienen sus propios paneles). */
export function buildResources(
  plugins: PluginInfo[], colorPresets: ColorPreset[], animationPresets: AnimationPreset[], cardUrl: (pluginId: string) => string,
): Record<ResourceTab, Resource[]> {
  const out = Object.fromEntries(RESOURCE_TABS.map((t) => [t, [] as Resource[]])) as Record<ResourceTab, Resource[]>
  const byName = (a: Resource, b: Resource) => a.name.localeCompare(b.name, 'es')
  for (const p of plugins) {
    if (p.status !== 'loaded') continue
    const base = { ref: p.id, name: p.name ?? p.id, description: p.description ?? '', card: p.has_card ? cardUrl(p.id) : undefined }
    if (p.type === 'graphics_template') {
      const tab: ResourceTab = isSticker(p.id) ? 'stickers' : 'text'
      out[tab].push({ ...base, key: `t:${p.id}`, tab, kind: 'template' })
    } else if (p.type === 'effect') {
      out.effects.push({ ...base, key: `e:${p.id}`, tab: 'effects', kind: 'effect', badge: PREVIEW_BADGE[p.preview ?? ''] })
    } else if (p.type === 'transition') {
      out.transitions.push({ ...base, key: `x:${p.id}`, tab: 'transitions', kind: 'transition' })
    }
  }
  for (const c of colorPresets) {
    out.filters.push({ key: `c:${c.id}`, tab: 'filters', kind: 'color', ref: c.id, name: c.name, description: c.description ?? '',
      color: c.color, badge: c.builtin ? undefined : 'Tuyo' })
  }
  for (const a of animationPresets) {
    out.animations.push({ key: `a:${a.id}`, tab: 'animations', kind: 'animation', ref: a.id, name: a.name, description: a.description ?? '',
      slot: a.kind, badge: SLOT_LABELS[a.kind], animation: a })
  }
  for (const t of ['text', 'stickers', 'effects', 'transitions', 'filters'] as ResourceTab[]) out[t].sort(byName)
  const order: Record<AnimationSlot, number> = { in: 0, out: 1, loop: 2 }
  out.animations.sort((a, b) => order[a.slot!] - order[b.slot!] || byName(a, b))
  return out
}

const fold = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()

/** Búsqueda sin distinguir mayúsculas ni tildes: todas las palabras deben estar en el nombre o la descripción. */
export function searchResources(items: Resource[], query: string): Resource[] {
  const words = fold(query).split(/\s+/).filter(Boolean)
  if (!words.length) return items
  return items.filter((r) => {
    const text = fold(`${r.name} ${r.description} ${r.badge ?? ''}`)
    return words.every((w) => text.includes(w))
  })
}

// ---- Qué hace cada recurso ------------------------------------------------------------------------------------------

export interface Target {
  /** Instante (flicks) para los recursos que se colocan en la línea de tiempo (textos y stickers). */
  time: number
  /** Pista donde se soltó, si es una pista de gráficos. */
  trackId?: string
  /** Clips a los que se aplica (los seleccionados o el clip sobre el que se soltó). */
  clipIds: string[]
}

export type Plan = { ok: true; ops: Record<string, unknown>[]; label: string } | { ok: false; reason: string }

const SOUND = ['audio', 'music', 'voice']
export const MAX_EFFECTS = 8

/** Clips de imagen (vídeo o foto en una pista de imagen) entre los indicados: los que admiten efectos, filtros y animaciones. */
export function visualClips(tracks: Track[], ids: string[], media: ReadonlyMap<string, MediaItem>): Clip[] {
  const wanted = new Set(ids)
  return tracks.flatMap((t) => (SOUND.includes(t.kind) ? [] : t.clips.filter((c) =>
    wanted.has(c.id) && !c.scene && !c.sequence && ['video', 'image'].includes(media.get(c.media_id ?? '')?.kind ?? ''))))
}

export function planFor(resource: Resource, target: Target, tracks: Track[], media: ReadonlyMap<string, MediaItem>, frame: number): Plan {
  if (resource.kind === 'template') {
    return { ok: true, label: `Añadir «${resource.name}»`,
      ops: [{ op: 'graphic.add', template: { id: resource.ref }, start: target.time, ...(target.trackId ? { track_id: target.trackId } : {}) }] }
  }
  const clips = visualClips(tracks, target.clipIds, media)
  if (!clips.length) {
    return { ok: false, reason: target.clipIds.length
      ? 'Este recurso solo se aplica a clips de vídeo o imagen.'
      : 'Selecciona uno o varios clips de vídeo o imagen, o suelta el recurso sobre uno.' }
  }
  const n = clips.length
  const many = n > 1 ? ` a ${n} clips` : ''
  switch (resource.kind) {
    case 'effect': {
      const full = clips.filter((c) => effectsOf(c).length >= MAX_EFFECTS)
      if (full.length) return { ok: false, reason: `Un clip admite como mucho ${MAX_EFFECTS} efectos.` }
      return { ok: true, label: `Efecto «${resource.name}»${many}`,
        ops: clips.map((c) => ({ op: 'clip.update', clip_ids: [c.id], params: { effects: [...effectsOf(c), { plugin: resource.ref }] } })) }
    }
    case 'transition': {
      const duration = Math.max(frame, Math.round((0.5 * F) / frame) * frame)
      return { ok: true, label: `Transición «${resource.name}»${many}`,
        ops: clips.map((c) => ({ op: 'transition.set', clip_id: c.id, plugin: resource.ref, duration })) }
    }
    case 'color':
      return { ok: true, label: `Filtro «${resource.name}»${many}`,
        ops: [{ op: 'clip.update', clip_ids: clips.map((c) => c.id), params: { color: resource.color } }] }
    case 'animation':
      return { ok: true, label: `Animación de ${SLOT_LABELS[resource.slot!].toLowerCase()} «${resource.name}»${many}`,
        ops: [{ op: 'clip.animate', clip_ids: clips.map((c) => c.id), slot: resource.slot, preset: resource.ref }] }
  }
}

function effectsOf(clip: Clip): { plugin: string }[] {
  return ((clip.params as Record<string, unknown> | undefined)?.effects as { plugin: string }[] | undefined) ?? []
}

/** Clip de una pista que está bajo un instante (para soltar un recurso sobre él). */
export function clipAt(track: Track, time: number): Clip | null {
  return track.clips.find((c) => c.timeline_start <= time && time < c.timeline_start + c.duration) ?? null
}

// ---- Vista previa de una animación en su tarjeta ------------------------------------------------------------------

const CSS_EASE: Record<string, string> = {
  linear: 'linear', hold: 'steps(1, end)', ease_in: 'ease-in', ease_out: 'ease-out', ease_in_out: 'ease-in-out',
  ease_in_cubic: 'cubic-bezier(0.32, 0, 0.67, 0)', ease_out_cubic: 'cubic-bezier(0.33, 1, 0.68, 1)',
  ease_in_out_cubic: 'cubic-bezier(0.65, 0, 0.35, 1)', bezier: 'cubic-bezier(0.83, 0, 0.17, 1)',
}

/** Fotogramas clave de la Web Animations API que imitan el preset sobre un cuadrado de la tarjeta. El cuadrado mide un
 *  tercio de la tarjeta: x e y (fracciones del lienzo) se muestran como porcentaje del ancho de la tarjeta. */
export function animationKeyframes(preset: AnimationPreset): Keyframe[] {
  const us = [...new Set(Object.values(preset.tracks).flatMap((c) => c.map((p) => p.u)))].sort((a, b) => a - b)
  const at = (param: string, u: number) => {
    const curve = preset.tracks[param]
    if (!curve) return param === 'opacity' || param === 'zoom' ? 1 : 0
    const i = curve.findIndex((p) => p.u >= u)
    if (i <= 0) return curve[Math.max(0, i)].v
    const a = curve[i - 1], b = curve[i]
    return a.v + ((b.v - a.v) * (u - a.u)) / (b.u - a.u) // lineal entre puntos: solo es la muestra de la tarjeta
  }
  return us.map((u) => {
    const easing = Object.values(preset.tracks).map((c) => c.find((p) => p.u === u)?.ease).find(Boolean) ?? 'linear'
    return {
      offset: u,
      opacity: at('opacity', u),
      transform: `translate(${at('x', u) * 300}%, ${at('y', u) * 300}%) scale(${at('zoom', u)}) rotate(${at('rotation', u)}deg)`,
      easing: CSS_EASE[easing] ?? 'linear',
    }
  })
}
