/* Archivo generado por scripts/gen-types.mjs a partir de /schemas. No editar a mano. */

/**
 * Manifiesto plugin.json de una extensión.
 */
export interface PluginManifest {
  schema_version: 1;
  /**
   * Identificador con puntos, p. ej. builtin.transition.crossfade
   */
  id: string;
  name: string;
  description?: string;
  version: string;
  type: "effect" | "transition" | "graphics_template" | "audio_processor" | "ai_tool" | "exporter";
  /**
   * Rango de versiones del API del núcleo compatible: min <= v < max_exclusive.
   */
  core_api: {
    min: string;
    max_exclusive: string;
  };
  capabilities?: string[];
  /**
   * Capacidades o plugins requeridos (por id).
   */
  dependencies?: string[];
  /**
   * JSON Schema de los parámetros; la UI genera el formulario a partir de él.
   */
  config_schema?: {
    [k: string]: unknown;
  };
  inputs?: Port[];
  outputs?: Port[];
  permissions: (
    "fs.read:project" | "fs.read:media" | "fs.write:cache" | "fs.write:temp" | "fs.write:exports" | "gpu" | "network"
  )[];
  entry:
    | {
        kind: "declarative";
        /**
         * Plantilla de filtro con {parametros}.
         */
        ffmpeg_filter?: string;
        /**
         * Archivo GLSL relativo al plugin.
         */
        preview_shader?: string;
        /**
         * Escena de motion graphics relativa al plugin.
         */
        scene?: string;
        /**
         * La salida del efecto lleva canal alfa (transparencia).
         */
        alpha?: boolean;
        /**
         * Fidelidad del shader de vista previa respecto a la exportación con FFmpeg; «none» = el efecto solo se ve al exportar (filtros que miran varios fotogramas).
         */
        preview?: "exact" | "approximate" | "none";
      }
    | {
        kind: "python";
        module: string;
        timeout_s?: number;
        max_memory_mb?: number;
      };
  tests?: string[];
}
export interface Port {
  name: string;
  kind: "video" | "audio" | "image" | "captions" | "timeline" | "scene" | "params" | "text";
}
