/* Archivo generado por scripts/gen-types.mjs a partir de /schemas. No editar a mano. */

/**
 * Estado verificable de cada módulo de la arquitectura.
 */
export interface ModuleRegistry {
  schema_version: 1;
  modules: {
    id: string;
    name: string;
    status: "planned" | "in_development" | "implemented" | "tested" | "blocked";
    phase: number;
    depends_on: string[];
    location: string[];
    notes?: string;
  }[];
}
