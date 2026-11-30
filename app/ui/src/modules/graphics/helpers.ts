// Utilidades puras de los gráficos (sin DOM).
import type { Clip, PluginInfo } from '../../api/types'
import { walk } from '../../render/scene/helpers'
import type { Scene, SceneNode, TextNode } from '../../render/scene/types'

export const sceneOf = (clip: Clip): Scene | null => (clip.scene ? (clip.scene as unknown as Scene) : null)

export const ORIGIN_LABEL: Record<string, string> = {
  user: 'Hecho a mano',
  template: 'De una plantilla',
  ai_suggested: 'Sugerido por la IA',
  ai_generated: 'Generado por la IA',
  simulated: 'Simulado',
}

export const KIND_LABEL: Record<string, string> = {
  number: 'Cifra',
  steps: 'Pasos',
  compare: 'Comparación',
  intro: 'Presentación',
  definition: 'Definición',
  highlight: 'Idea clave',
}

/** Nodos de texto de una escena (los que se pueden editar a mano). */
export function textNodes(scene: Scene): TextNode[] {
  return [...walk(scene.nodes)].filter((n): n is TextNode => n.type === 'text')
}

export const nodeTitle = (n: SceneNode): string =>
  n.type === 'text' ? (n.text ?? '').slice(0, 40) || n.id : n.name || (n.type === 'shape' ? `Forma · ${n.shape}` : n.type === 'image' ? 'Imagen' : 'Grupo')

/** Valores de los parámetros de plantilla guardados en el clip, rellenados con los por defecto del plugin. */
export function templateValues(clip: Clip, plugin: PluginInfo | undefined): Record<string, unknown> {
  const given = (clip.template?.params ?? {}) as Record<string, unknown>
  const out: Record<string, unknown> = {}
  for (const [name, spec] of Object.entries(plugin?.config_schema?.properties ?? {})) out[name] = given[name] ?? spec.default
  return out
}

/** Pistas de video: el clip anterior pegado a `clip` en su pista (para las transiciones), si lo hay. */
export function previousAbutting(tracks: { clips: Clip[] }[], clip: Clip): Clip | null {
  for (const t of tracks) {
    if (!t.clips.some((c) => c.id === clip.id)) continue
    return t.clips.find((c) => c.timeline_start + c.duration === clip.timeline_start) ?? null
  }
  return null
}
