/* Archivo generado por scripts/gen-types.mjs a partir de /schemas. No editar a mano. */

/**
 * Plan de edición v1 propuesto por la IA. La IA solo propone: el motor lo valida y lo aplica como una operación deshacible. En esta versión solo se generan operaciones remove_range; las demás están reservadas para fases posteriores.
 */
export interface EditPlan {
  schema_version: 1;
  id: string;
  project_id: string;
  project_version?: number;
  created_at: string;
  /**
   * Instrucción original del usuario.
   */
  request?: string;
  profile?: string | null;
  /**
   * Medio analizado.
   */
  media_id?: string;
  /**
   * Cómo se generó: configuración, motor de voz, modelo de lenguaje (si se usó), tiempos y cobertura.
   */
  analysis?: {
    [k: string]: unknown;
  };
  /**
   * Resumen, temas y títulos propuestos (solo informativos; no son operaciones).
   */
  insights?: {
    [k: string]: unknown;
  };
  /**
   * Operación del historial del proyecto con la que se aplicó el plan (seq) y cuándo.
   */
  applied?: {
    seq?: number;
    at?: string;
    operation_ids?: string[];
    [k: string]: unknown;
  } | null;
  operations: Operation[];
}
export interface Operation {
  id: string;
  op:
    | "remove_range"
    | "keep_range"
    | "reorder"
    | "add_caption_track"
    | "edit_caption"
    | "add_graphic"
    | "audio_adjust"
    | "color_adjust"
    | "add_music"
    | "add_marker";
  source_ref?: SourceRange;
  timeline_ref?: {
    /**
     * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
     */
    start?: number;
    /**
     * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
     */
    end?: number;
    [k: string]: unknown;
  };
  params?: {
    [k: string]: unknown;
  };
  category?:
    | "silence"
    | "filler"
    | "repetition"
    | "false_start"
    | "off_topic"
    | "structure"
    | "visual"
    | "audio"
    | "color"
    | "captions"
    | "other";
  reason: string;
  confidence: number;
  depends_on?: string[];
  /**
   * Procedencia de un elemento; la UI la muestra siempre.
   */
  origin: "user" | "ai_suggested" | "ai_generated" | "template" | "simulated";
  status: "proposed" | "accepted" | "rejected" | "applied" | "reverted";
}
export interface SourceRange {
  media_id: string;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  start: number;
  /**
   * Tiempo entero en flicks (1/705600000 s). Ver ADR-05.
   */
  end: number;
}
