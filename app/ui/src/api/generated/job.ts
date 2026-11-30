/* Archivo generado por scripts/gen-types.mjs a partir de /schemas. No editar a mano. */

/**
 * Trabajo de fondo en la cola (M17).
 */
export interface Job {
  id: string;
  /**
   * p. ej. media.proxy, asr.transcribe, render.export
   */
  type: string;
  project_id?: string | null;
  status: "queued" | "running" | "cancelling" | "cancelled" | "failed" | "done";
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  params: {
    [k: string]: unknown;
  };
  progress: number;
  eta_s?: number | null;
  message?: string | null;
  resources?: {
    /**
     * Cupo de GPU (la cola usa este; ver jobs/queue.py).
     */
    gpu?: number;
    /**
     * Reservado; la cola todavía no lo usa.
     */
    gpu_vram_mb?: number;
    cpu_heavy?: number;
    disk_io?: number;
  };
  /**
   * Su tipo se puede reintentar desde Tareas (si falló o se canceló).
   */
  retryable?: boolean;
  /**
   * Tarea de la que esta es un reintento.
   */
  retry_of?: string;
  /**
   * Reintento que se hizo de esta tarea (solo se reintenta una vez).
   */
  retried_by?: string;
  /**
   * Estado para reanudar.
   */
  checkpoint?: {
    [k: string]: unknown;
  } | null;
  cache_key?: string | null;
  result?: {
    [k: string]: unknown;
  } | null;
  error?: {
    code: string;
    user_message: string;
    detail?: string;
    [k: string]: unknown;
  } | null;
}
