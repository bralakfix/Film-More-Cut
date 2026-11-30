/* Archivo generado por scripts/gen-types.mjs a partir de /schemas. No editar a mano. */

export type Status = "available" | "degraded" | "missing_dependency" | "disabled" | "planned" | "error";

/**
 * Informe de capacidades detectadas en el equipo actual.
 */
export interface CapabilityReport {
  schema_version: 1;
  generated_at: string;
  capabilities: Descriptor[];
}
export interface Descriptor {
  id: string;
  module: string;
  title: string;
  version?: string | null;
  status: Status;
  /**
   * Explicación legible del estado.
   */
  reason?: string | null;
  provides: string[];
  requires: string[];
  device: "cpu" | "gpu" | "any";
  /**
   * Funciona sin conexión una vez instalado.
   */
  offline?: boolean;
  details?: {
    [k: string]: unknown;
  };
}
