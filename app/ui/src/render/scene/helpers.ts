// Utilidades puras de escenas (sin DOM): qué fuentes e imágenes usa una escena y cómo se recorre.
import type { Scene, SceneNode } from './types'

export function* walk(nodes: SceneNode[]): Generator<SceneNode> {
  for (const n of nodes) {
    yield n
    if (n.type === 'group') yield* walk(n.children)
  }
}

/** Pares [familia, estilo] de las fuentes que usa el texto de la escena. */
export function sceneFonts(scene: Scene): [string, string][] {
  const out = new Map<string, [string, string]>()
  for (const n of walk(scene.nodes)) {
    if (n.type !== 'text') continue
    const pair: [string, string] = [n.font ?? 'Montserrat', n.style ?? 'Regular']
    out.set(pair.join('|'), pair)
  }
  return [...out.values()]
}

/** Orígenes de imagen («asset:…» / «media:id») de la escena. */
export function sceneImages(scene: Scene): string[] {
  return [...new Set([...walk(scene.nodes)].filter((n) => n.type === 'image').map((n) => (n as { src: string }).src))]
}

/** ¿Un nodo tiene animación (keyframes) o ventana de tiempo? Sirve para saber si hay que redibujar al avanzar el tiempo. */
export function isAnimated(scene: Scene): boolean {
  return [...walk(scene.nodes)].some((n) => n.start !== undefined || n.end !== undefined || Object.keys(n.keys ?? {}).length > 0)
}
