// Tutorial de bienvenida (etapa 10 del plan A–H): pasos y requisitos de modelos por herramienta.
// El paso de modelos solo INFORMA y lleva al panel «Modelos de IA»: nunca descarga nada.

import type { Requirement, Tool } from '../toolbox/catalog'

export interface WelcomeStep {
  title: string
  body: string[]
}

export const STEPS: WelcomeStep[] = [
  {
    title: 'Bienvenido a Film-More-Cut',
    body: [
      'Un editor de vídeo con IA que funciona en tu equipo: transcribir, subtitular, interpretar comentarios o buscar momentos destacados no envía nada a internet.',
      'Este recorrido dura un minuto. Puedes omitirlo con Esc y volver a abrirlo en «Ayuda → Tutorial de bienvenida…».',
    ],
  },
  {
    title: 'Proyectos y medios',
    body: [
      'En «Inicio» creas un proyecto (elige la relación de aspecto) o abres uno reciente.',
      'Importa vídeos, audios e imágenes desde «Medios» o arrastrándolos. El archivo original nunca se modifica.',
    ],
  },
  {
    title: 'La línea de tiempo',
    body: [
      'Arrastra los medios a la línea de tiempo. Clic para seleccionar, Mayús+clic para un rango, Ctrl+clic para añadir o quitar.',
      'En el inspector de un clip puedes cambiar color, volumen o velocidad solo durante un tramo («Efectos por tramo»). Todo se deshace con Ctrl+Z.',
    ],
  },
  {
    title: 'Subtítulos y comentarios a la IA',
    body: [
      '«Subtítulos» transcribe con Whisper en local. «Comentarios e IA» convierte notas como «acorta esta pausa» o «pon un sticker de estrella arriba a la derecha» en cambios que revisas antes de aplicar.',
      'En un comentario puedes adjuntar una imagen (se importa al proyecto) o un sticker, y elegir dónde ponerlo.',
    ],
  },
  {
    title: 'Tareas y recursos',
    body: [
      'Lo que tarda (exportar, transcribir, analizar) va a «Tareas», con su progreso y la opción de reintentar.',
      'Abajo a la izquierda ves el uso de CPU, RAM, VRAM y disco. En «Diagnóstico → Sistema» puedes decidir cuántas tareas pesadas van a la vez y si la IA usa la GPU o solo la CPU y la RAM.',
    ],
  },
  {
    title: 'Modelos de IA que necesita cada herramienta',
    body: ['Las herramientas de IA necesitan un modelo instalado. Aquí ves cuál, su tamaño y su licencia. Nada se descarga sin que lo confirmes en «Modelos de IA».'],
  },
]

export interface ModelInfo {
  id: string
  name: string
  kind: string
  license: string
  download_bytes: number
  status?: { state?: string }
}

export interface NeedRow {
  label: string
  optional: boolean
  installed: boolean
  /** Opción recomendada para instalar si falta: la más pequeña de su tipo. */
  suggestion: ModelInfo | null
}

export interface ToolNeeds {
  tool: string
  needs: NeedRow[]
}

const KIND_LABEL: Record<string, string> = { asr: 'Transcripción (Whisper)', llm: 'Modelo de lenguaje' }
const INSTALLED = ['installed', 'outdated']

export function sizeLabel(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toLocaleString('es-ES', { maximumFractionDigits: 1 })} GB`
  return `${Math.max(1, Math.round(bytes / 1024 ** 2)).toLocaleString('es-ES')} MB`
}

function need(req: Requirement, models: ModelInfo[]): NeedRow {
  const optional = !!req.optional
  if ('kind' in req) {
    const ofKind = models.filter((m) => m.kind === req.kind)
    const installed = ofKind.some((m) => INSTALLED.includes(m.status?.state ?? ''))
    const smallest = [...ofKind].sort((a, b) => a.download_bytes - b.download_bytes)[0] ?? null
    return { label: KIND_LABEL[req.kind] ?? req.kind, optional, installed, suggestion: installed ? null : smallest }
  }
  const m = models.find((x) => x.id === req.model) ?? null
  return { label: m?.name ?? req.model, optional, installed: INSTALLED.includes(m?.status?.state ?? ''), suggestion: m && !INSTALLED.includes(m.status?.state ?? '') ? m : null }
}

/** Herramientas con requisitos de modelos, en el orden del catálogo, sin repetir el nombre. */
export function toolNeeds(tools: Tool[], models: ModelInfo[]): ToolNeeds[] {
  const seen = new Set<string>()
  const out: ToolNeeds[] = []
  for (const t of tools) {
    if (!t.requires?.length || seen.has(t.name)) continue
    seen.add(t.name)
    out.push({ tool: t.name, needs: t.requires.map((r) => need(r, models)) })
  }
  return out
}
