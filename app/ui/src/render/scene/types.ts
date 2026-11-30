// Escena de gráficos: ver schemas/scene.schema.json y engine/graphics/scene.py (sistema de coordenadas y unidades).

export type Ease =
  | 'linear'
  | 'hold'
  | 'ease_in'
  | 'ease_out'
  | 'ease_in_out'
  | 'ease_in_cubic'
  | 'ease_out_cubic'
  | 'ease_in_out_cubic'
  | 'ease_out_back'
  | 'bezier'

export interface Keyframe {
  /** Flicks desde el inicio de la escena. */
  t: number
  v: number
  ease?: Ease
}

export type Keys = Record<string, Keyframe[]>

export interface Stroke {
  color: string
  width: number
}

interface Base {
  id: string
  name?: string
  visible?: boolean
  start?: number
  end?: number
  x?: number
  y?: number
  ax?: number
  ay?: number
  rotation?: number
  scale?: number
  scale_x?: number
  scale_y?: number
  opacity?: number
  width?: number
  height?: number
  width_frac?: number
  height_frac?: number
  size?: number
  value?: number
  draw?: number
  curve?: number
  dx?: number
  dy?: number
  keys?: Keys
}

export interface TextNode extends Base {
  type: 'text'
  text?: string
  font?: string
  style?: 'Regular' | 'Bold' | 'Italic'
  color?: string
  align?: 'left' | 'center' | 'right'
  line_height?: number
  max_width_frac?: number
  decimals?: number
  stroke?: Stroke
  shadow?: { color: string; blur?: number; dx?: number; dy?: number }
  bg?: { color: string; padding?: number; radius?: number }
}

export interface ShapeNode extends Base {
  type: 'shape'
  shape: 'rect' | 'ellipse' | 'line' | 'arrow'
  fill?: string
  stroke?: Stroke
  radius?: number
  head?: number
}

export interface ImageNode extends Base {
  type: 'image'
  src: string
  fit?: 'contain' | 'cover'
  radius?: number
}

export interface GroupNode extends Base {
  type: 'group'
  children: SceneNode[]
}

export interface PathPoint {
  x: number
  y: number
  in_x?: number
  in_y?: number
  out_x?: number
  out_y?: number
}

export interface PathNode extends Base {
  type: 'path'
  points: PathPoint[]
  closed?: boolean
  fill?: string
  stroke?: Stroke
}

export type SceneNode = TextNode | ShapeNode | ImageNode | GroupNode | PathNode

export interface Scene {
  schema_version: 1
  name?: string
  background?: string | null
  nodes: SceneNode[]
}
