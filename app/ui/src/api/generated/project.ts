/* Archivo generado por scripts/gen-types.mjs a partir de /schemas. No editar a mano. */

/**
 * @minItems 2
 * @maxItems 32
 */
export type Curve = [
  {
    u: number;
    v: number;
    ease?:
      | "linear"
      | "hold"
      | "ease_in"
      | "ease_out"
      | "ease_in_out"
      | "ease_in_cubic"
      | "ease_out_cubic"
      | "ease_in_out_cubic"
      | "bezier"
      | "custom";
    /**
     * @minItems 4
     * @maxItems 4
     */
    curve?: [number, number, number, number];
  },
  {
    u: number;
    v: number;
    ease?:
      | "linear"
      | "hold"
      | "ease_in"
      | "ease_out"
      | "ease_in_out"
      | "ease_in_cubic"
      | "ease_out_cubic"
      | "ease_in_out_cubic"
      | "bezier"
      | "custom";
    /**
     * @minItems 4
     * @maxItems 4
     */
    curve?: [number, number, number, number];
  },
  ...{
    u: number;
    v: number;
    ease?:
      | "linear"
      | "hold"
      | "ease_in"
      | "ease_out"
      | "ease_in_out"
      | "ease_in_cubic"
      | "ease_out_cubic"
      | "ease_in_out_cubic"
      | "bezier"
      | "custom";
    /**
     * @minItems 4
     * @maxItems 4
     */
    curve?: [number, number, number, number];
  }[]
];
export type TextNode = NodeBase & {
  type?: "text";
  text?: string;
  font?: string;
  style?: "Regular" | "Bold" | "Italic";
  color?: string;
  align?: "left" | "center" | "right";
  line_height?: number;
  max_width_frac?: number;
  decimals?: number;
  stroke?: Stroke;
  shadow?: {
    color?: string;
    blur?: number;
    dx?: number;
    dy?: number;
  };
  bg?: {
    color?: string;
    padding?: number;
    radius?: number;
  };
  [k: string]: unknown;
};
export type ShapeNode = NodeBase & {
  type?: "shape";
  shape?: "rect" | "ellipse" | "line" | "arrow";
  fill?: string;
  stroke?: Stroke;
  radius?: number;
  head?: number;
  [k: string]: unknown;
};
export type ImageNode = NodeBase & {
  type?: "image";
  src?: string;
  fit?: "contain" | "cover";
  radius?: number;
  [k: string]: unknown;
};
export type GroupNode = NodeBase & {
  type?: "group";
  children?: (TextNode | ShapeNode | ImageNode | GroupNode | PathNode)[];
  [k: string]: unknown;
};
export type PathNode = NodeBase & {
  type: "path";
  /**
   * @minItems 2
   * @maxItems 500
   */
  points: [PathPoint, PathPoint, ...PathPoint[]];
  closed?: boolean;
  fill?: string;
  stroke?: Stroke;
  [k: string]: unknown;
};

/**
 * Documento canónico de un proyecto (v2: vínculos entre clips y transformaciones). Se guarda dentro del archivo .vedit (SQLite).
 */
export interface ProjectDocument {
  schema_version: 4;
  id: string;
  name: string;
  created_at: string;
  settings: {
    width: number;
    height: number;
    fps: Rational;
    sample_rate: 44100 | 48000;
    /**
     * Instantánea del perfil aplicado.
     */
    editing_profile?: {
      [k: string]: unknown;
    } | null;
    /**
     * Canal o tipo de video del proyecto: elige qué reglas de la memoria se aplican.
     */
    channel?: string | null;
    /**
     * La resolución y los fps se eligieron al crear el proyecto: el primer vídeo no los cambia.
     */
    format_locked?: boolean;
    export?: {
      [k: string]: unknown;
    } | null;
  };
  media: Media[];
  timeline: Timeline;
  /**
   * Secuencias anidadas (v4): montajes con sus propias pistas que se usan como clips compuestos en la línea de tiempo principal o en otra secuencia.
   */
  sequences?: Sequence[];
  captions?: CaptionSet[];
  /**
   * Estilo único de los subtítulos del proyecto (se normaliza en vedit_engine.captions.style).
   */
  caption_style?: {
    [k: string]: unknown;
  };
  comments?: Comment[];
  /**
   * Carpetas de la biblioteca de medios (existen aunque estén vacías). Los archivos no se mueven.
   *
   * @maxItems 200
   */
  media_folders?: string[];
  /**
   * Versiones alternativas del montaje (instantáneas de la línea de tiempo): manuales o generadas (corta, limpia).
   *
   * @maxItems 20
   */
  versions?:
    | []
    | [Version]
    | [Version, Version]
    | [Version, Version, Version]
    | [Version, Version, Version, Version]
    | [Version, Version, Version, Version, Version]
    | [Version, Version, Version, Version, Version, Version]
    | [Version, Version, Version, Version, Version, Version, Version]
    | [Version, Version, Version, Version, Version, Version, Version, Version]
    | [Version, Version, Version, Version, Version, Version, Version, Version, Version]
    | [Version, Version, Version, Version, Version, Version, Version, Version, Version, Version]
    | [Version, Version, Version, Version, Version, Version, Version, Version, Version, Version, Version]
    | [Version, Version, Version, Version, Version, Version, Version, Version, Version, Version, Version, Version]
    | [
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version
      ]
    | [
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version
      ]
    | [
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version
      ]
    | [
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version
      ]
    | [
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version
      ]
    | [
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version
      ]
    | [
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version
      ]
    | [
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version,
        Version
      ];
}
/**
 * Número racional exacto, p. ej. fps 30000/1001.
 */
export interface Rational {
  num: number;
  den: number;
}
export interface Media {
  id: string;
  /**
   * Ruta absoluta al original; nunca se modifica.
   */
  path: string;
  kind: "video" | "audio" | "image";
  fingerprint: string;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  duration?: number;
  /**
   * Metadatos normalizados de ffprobe.
   */
  probe?: {
    [k: string]: unknown;
  };
  proxy?: string | null;
  /**
   * Procedencia de un elemento; la UI la muestra siempre.
   */
  origin?: "user" | "ai_suggested" | "ai_generated" | "template" | "simulated";
  /**
   * Secciones guardadas del medio original (tramos con nombre en tiempo de origen). El medio no cambia.
   */
  sections?: {
    id: string;
    name: string;
    /**
     * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
     */
    start: number;
    /**
     * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
     */
    end: number;
    origin?: "user" | "split" | "highlight" | "scene";
    score?: number;
    reasons?: string[];
    text?: string;
  }[];
  /**
   * Carpeta de la biblioteca (una de media_folders).
   */
  folder?: string;
  /**
   * Etiquetas (hasta 20; lo comprueba la operación media.organize).
   */
  tags?: string[];
  favorite?: boolean;
  /**
   * Vídeo invertido (reproducción inversa) generado a partir del medio con este id.
   */
  reversed_from?: string;
  /**
   * Tramo del original [from, to) que contiene este vídeo invertido: el instante r del invertido es to − r del original.
   */
  reversed_range?: {
    /**
     * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
     */
    from: number;
    /**
     * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
     */
    to: number;
  };
  /**
   * Audio limpio por modelo generado a partir del medio con este id (se usa en lugar de su audio con el parámetro de clip audio_from).
   */
  denoised_from?: string;
  /**
   * Cómo se generó el audio limpio.
   */
  denoise?: {
    model?: string;
    atten_db?: number;
  };
}
export interface Timeline {
  tracks: Track[];
  /**
   * Marcadores de la línea de tiempo (Fase 10): instante, nombre, color y comentario.
   */
  markers?: {
    id: string;
    /**
     * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
     */
    time: number;
    name?: string;
    color: "red" | "orange" | "yellow" | "green" | "cyan" | "blue" | "purple" | "gray";
    comment?: string;
  }[];
}
export interface Track {
  id: string;
  kind: "video" | "audio" | "music" | "voice" | "caption" | "graphics";
  name?: string;
  locked?: boolean;
  muted?: boolean;
  solo?: boolean;
  hidden?: boolean;
  volume_db?: number;
  /**
   * Panorámica de la pista: −1 izquierda, 1 derecha.
   */
  pan?: number;
  clips: Clip[];
}
export interface Clip {
  id: string;
  media_id?: string | null;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  source_in?: number;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  timeline_start: number;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  duration: number;
  speed?: Rational;
  /**
   * Transformación, opacidad, color, audio, efectos.
   */
  params?: {
    [k: string]: unknown;
  };
  /**
   * Keyframes por parámetro: { 'opacity': [{t, v, ease}] }.
   */
  automation?: {
    [k: string]: {
      /**
       * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
       */
      t: number;
      v: unknown;
      ease?:
        | "linear"
        | "hold"
        | "ease_in"
        | "ease_out"
        | "ease_in_out"
        | "ease_in_cubic"
        | "ease_out_cubic"
        | "ease_in_out_cubic"
        | "bezier"
        | "custom";
      /**
       * Curva Bézier editable (ease = custom): [x1, y1, x2, y2] como cubic-bezier de CSS.
       *
       * @minItems 4
       * @maxItems 4
       */
      curve?: [number, number, number, number];
      [k: string]: unknown;
    }[];
  };
  /**
   * Animaciones de entrada, salida y bucle (ADR-0018). Cada una lleva una copia del preset; sus keyframes se generan en `automation` y se vuelven a generar al recortar o cambiar la duración. `base` guarda los keyframes propios del usuario de los parámetros animados.
   */
  animations?: {
    in?: AnimationSlot;
    out?: AnimationSlot;
    loop?: AnimationSlot;
    base?: {
      [k: string]: unknown[];
    };
  };
  /**
   * Procedencia de un elemento; la UI la muestra siempre.
   */
  origin?: "user" | "ai_suggested" | "ai_generated" | "template" | "simulated";
  /**
   * Vínculo: los clips con el mismo valor (p. ej. un vídeo y su audio separado) se mueven, recortan, dividen y eliminan juntos.
   */
  link?: string;
  /**
   * Clip compuesto (v4): id de una de las secuencias del proyecto (`sequences`); va en una pista de vídeo, sin medio (`media_id` nulo), y su imagen y su sonido son el montaje de esa secuencia. `source_in` es el instante de la secuencia en el que empieza.
   */
  sequence?: string;
  /**
   * Grupo (v3): los clips con el mismo valor, de cualquier pista y momento, se seleccionan, mueven, copian y eliminan juntos; cada uno se recorta por separado.
   */
  group?: string;
  /**
   * Efectos por tramo (etapa 12 del plan A–H) que afectan a este clip: id del efecto, tipo y valor anterior para poder quitarlo.
   */
  range_effects?: {
    id: string;
    kind: "color" | "volume" | "speed";
    prev?: unknown;
  }[];
  /**
   * Este clip es un escalón de una rampa de velocidad: id de la rampa, posición y número de escalones.
   */
  ramp?: {
    id: string;
    index: number;
    of: number;
    ease?: "linear" | "smooth";
    /**
     * Puntos {at, speed} con los que se creó la rampa (para volver a editarla).
     */
    points?: unknown[];
  };
  /**
   * Etiqueta del clip (p. ej. el nombre de la plantilla de un gráfico).
   */
  name?: string;
  scene?: Scene;
  /**
   * Plantilla de la que viene la escena: si cambia la duración del clip, la escena se rehace con estos parámetros.
   */
  template?: {
    id: string;
    params?: {
      [k: string]: unknown;
    };
    /**
     * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
     */
    duration?: number;
    aspect?: number;
  };
  /**
   * Transición desde el clip anterior de la pista (pegado a éste): plugin, duración y parámetros.
   */
  transition?: {
    plugin: string;
    /**
     * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
     */
    duration: number;
    params?: {
      [k: string]: unknown;
    };
  };
}
export interface AnimationSlot {
  preset: string;
  name: string;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  duration: number;
  tracks: {
    [k: string]: Curve;
  };
}
/**
 * Escena de un clip de una pista de gráficos.
 */
export interface Scene {
  schema_version: 1;
  name?: string;
  background?: string;
  nodes: (TextNode | ShapeNode | ImageNode | GroupNode | PathNode)[];
}
export interface NodeBase {
  id: string;
  type: "text" | "shape" | "image" | "group" | "path";
  name?: string;
  visible?: boolean;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  start?: number;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  end?: number;
  x?: number;
  y?: number;
  ax?: number;
  ay?: number;
  rotation?: number;
  scale?: number;
  scale_x?: number;
  scale_y?: number;
  opacity?: number;
  width?: number;
  height?: number;
  width_frac?: number;
  height_frac?: number;
  size?: number;
  value?: number;
  draw?: number;
  curve?: number;
  dx?: number;
  dy?: number;
  keys?: Keys;
  [k: string]: unknown;
}
/**
 * Curvas de keyframes por propiedad numérica.
 */
export interface Keys {
  [k: string]: Keyframe[];
}
export interface Keyframe {
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  t: number;
  v: number;
  ease?:
    | "linear"
    | "hold"
    | "ease_in"
    | "ease_out"
    | "ease_in_out"
    | "ease_in_cubic"
    | "ease_out_cubic"
    | "ease_in_out_cubic"
    | "ease_out_back"
    | "bezier";
}
export interface Stroke {
  color: string;
  width: number;
}
export interface PathPoint {
  x: number;
  y: number;
  in_x?: number;
  in_y?: number;
  out_x?: number;
  out_y?: number;
}
export interface Sequence {
  id: string;
  name: string;
  tracks: Track[];
}
/**
 * Subtítulos de UN medio. Las palabras viven en TIEMPO DE ORIGEN y se proyectan sobre el montaje: si se corta o mueve el video, los subtítulos siguen al contenido.
 */
export interface CaptionSet {
  id: string;
  media_id: string;
  language?: string | null;
  created_at?: string;
  /**
   * Cómo se generó: motor, modelo, idioma detectado, parámetros.
   */
  source?: {
    [k: string]: unknown;
  };
  segments: CaptionSegment[];
  /**
   * Color del texto de cada hablante (por su nombre, el de captionWord.speaker).
   *
   * @maxItems 32
   */
  speakers?: {
    name: string;
    color: string;
  }[];
}
/**
 * Un subtítulo (cue). Su inicio y fin salen de sus palabras salvo que se ajusten a mano (start/end).
 */
export interface CaptionSegment {
  id: string;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  start?: number;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  end?: number;
  /**
   * @minItems 1
   */
  words: [CaptionWord, ...CaptionWord[]];
}
export interface CaptionWord {
  id: string;
  text: string;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  start: number;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  end: number;
  probability?: number;
  /**
   * Palabra dudosa: el modelo no estaba seguro; requiere revisión.
   */
  uncertain?: boolean;
  /**
   * Palabra resaltada a propósito.
   */
  emphasis?: boolean;
  speaker?: string | null;
}
/**
 * Comentario de revisión anclado al tiempo de ORIGEN del medio, para que sobreviva a las ediciones.
 */
export interface Comment {
  id: string;
  text: string;
  type: "general" | "cut" | "captions" | "audio" | "graphic" | "color" | "other";
  status: "pending" | "processed" | "accepted" | "rejected";
  /**
   * Qué pasó al procesar el comentario.
   */
  result?: string | null;
  created_at: string;
  /**
   * Versión del proyecto al crearlo.
   */
  project_version: number;
  author?: "user";
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  timeline_time: number;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  duration?: number;
  /**
   * Imagen importada al proyecto o sticker incluido que el comentario pide poner (etapa 11 del plan A–H).
   */
  attachment?: {
    kind: "image" | "sticker";
    media_id?: string;
    template?: string;
    position?:
      "top_left" | "top" | "top_right" | "left" | "center" | "right" | "bottom_left" | "bottom" | "bottom_right";
  };
  anchor?: {
    media_id: string;
    clip_id?: string | null;
    /**
     * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
     */
    source_time: number;
  } | null;
}
export interface Version {
  id: string;
  name: string;
  kind: "manual" | "short" | "clean";
  created_at: string;
  note?: string | null;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  duration: number;
  tracks: Track[];
  /**
   * Marcadores de la línea de tiempo (Fase 10): instante, nombre, color y comentario.
   */
  markers?: {
    id: string;
    /**
     * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
     */
    time: number;
    name?: string;
    color: "red" | "orange" | "yellow" | "green" | "cyan" | "blue" | "purple" | "gray";
    comment?: string;
  }[];
  /**
   * Cómo se generó: objetivo, frases quitadas, método de puntuación, etc.
   */
  meta?: {
    [k: string]: unknown;
  };
}
