// Catálogo central de herramientas: de aquí salen los accesos rápidos del inicio, la caja de herramientas y las fichas.
// Para añadir, quitar o reordenar una herramienta basta con tocar esta lista.
//
// Regla de honestidad: «ready» (funcional) exige citar en `tests` los archivos de pytest que la prueban; una prueba de
// Vitest comprueba que existen. Lo que no está terminado lleva su estado real, qué hay hoy y qué falta.
import {
  Activity, AudioLines, AudioWaveform, Bookmark, Captions, Clapperboard, Crop, Crosshair, Eraser, Gauge, GitBranch,
  ImagePlus, Languages, Layers, MessageSquareText, Mic, Monitor, MonitorPlay, Music, Music4, Palette, PenLine, Rewind,
  ScanFace, Scissors, ScissorsLineDashed, SlidersVertical, SpellCheck, Sticker, TextCursorInput, UserRound, Users, Vibrate,
  Video, WandSparkles, Zap, type LucideIcon,
} from 'lucide-react'
import type { ExtraPanel, InspectorTab, LibraryTab } from '../editor/layout'

export type ToolStatus = 'ready' | 'partial' | 'dev' | 'needs_model' | 'external' | 'unavailable'

export const STATUS_LABEL: Record<ToolStatus, string> = {
  ready: 'Funcional',
  partial: 'Parcial',
  dev: 'En desarrollo',
  needs_model: 'Requiere modelo',
  external: 'Requiere servicio externo',
  unavailable: 'No disponible',
}

export const STATUS_HINT: Record<ToolStatus, string> = {
  ready: 'Implementada y con pruebas automáticas.',
  partial: 'Hace una parte de lo que promete el nombre; la ficha dice qué falta.',
  dev: 'Se puede hacer en este equipo con lo que ya hay instalado, pero todavía no está hecha.',
  needs_model: 'Necesita un modelo de IA que no está en el editor; habría que evaluarlo antes de descargar nada.',
  external: 'Depende de un servicio en Internet.',
  unavailable: 'No existe todavía en el editor.',
}

export type ToolCategory =
  | 'video' | 'audio' | 'captions' | 'color' | 'compose' | 'automation' | 'generate' | 'capture' | 'export' | 'project'

export const CATEGORIES: { id: ToolCategory; label: string }[] = [
  { id: 'video', label: 'Edición de vídeo' },
  { id: 'audio', label: 'Edición de audio' },
  { id: 'captions', label: 'Subtítulos y transcripción' },
  { id: 'color', label: 'Color y efectos' },
  { id: 'compose', label: 'Composición y seguimiento' },
  { id: 'automation', label: 'Automatización' },
  { id: 'generate', label: 'Generación con IA' },
  { id: 'capture', label: 'Grabación y captura' },
  { id: 'export', label: 'Conversión y exportación' },
  { id: 'project', label: 'Herramientas de proyecto' },
]

/** Dónde lleva la herramienta. «clip»: necesita un clip seleccionado en la línea de tiempo para verse. */
export type ToolOpen =
  | { to: 'inspector'; tab: InspectorTab; clip?: 'video' | 'any' }
  | { to: 'panel'; panel: ExtraPanel }
  | { to: 'library'; tab: LibraryTab }
  | { to: 'source' }
  | { to: 'export' }
  | { to: 'sheet' }

/** Modelos que necesita: un id concreto de config/models.json, o «cualquier modelo de voz / de lenguaje». */
export type Requirement = { model: string; optional?: boolean } | { kind: 'asr' | 'llm'; optional?: boolean }

export interface Tool {
  id: string
  name: string
  description: string
  keywords?: string[]
  category: ToolCategory
  icon: LucideIcon
  ai: boolean
  status: ToolStatus
  /** Archivos de tests/python que la prueban (obligatorio si está «ready»). */
  tests?: string[]
  open: ToolOpen
  featured?: boolean
  requires?: Requirement[]
  /** Qué hay hoy (parcial o no disponible) y qué falta. */
  now?: string
  missing?: string
  /** Lo más parecido que ya existe. */
  alternative?: { label: string; open: ToolOpen }
}

const SHEET: ToolOpen = { to: 'sheet' }

export const TOOLS: Tool[] = [
  // ---- Las de la referencia, en su orden ------------------------------------------------------------------
  {
    id: 'smart-clips', name: 'Clips cortos inteligentes', category: 'automation', icon: Clapperboard, ai: true, featured: true,
    description: 'Busca los mejores momentos de un vídeo largo para convertirlos en clips cortos.',
    keywords: ['momentos destacados', 'shorts', 'reels'], status: 'partial', open: { to: 'source' },
    requires: [{ kind: 'asr' }, { kind: 'llm', optional: true }],
    now: 'En «Medio original», hasta 80 momentos destacados de 5 s a 5 min, en todo el medio o solo en los tramos que elijas, calculados con el volumen y el ritmo de la voz y con lo que se dice (y el modelo de lenguaje, si está instalado). Se ven sobre la forma de onda, se previsualizan, se editan uno a uno, se ordenan y se guardan como secciones o se envían a la línea de tiempo.',
    missing: 'No genera todavía el clip corto terminado (vertical, con subtítulos) en un solo paso, y no mira la imagen.',
  },
  {
    id: 'scene-cut', name: 'Corte de escena inteligente', category: 'video', icon: ScissorsLineDashed, ai: false, featured: true,
    description: 'Detecta los cambios de plano de un clip y lo divide en sus escenas.',
    keywords: ['escenas', 'planos', 'dividir'], status: 'ready', tests: ['test_phase10_tools.py'],
    open: { to: 'inspector', tab: 'video', clip: 'video' },
  },
  {
    id: 'enhance', name: 'Mejora de vídeo con IA', category: 'color', icon: WandSparkles, ai: true, featured: true,
    description: 'Mejorar la nitidez, el ruido o la resolución de un vídeo con un modelo de IA.',
    keywords: ['escalar', 'nitidez', 'ruido', 'upscale'], status: 'needs_model', open: SHEET,
    now: 'Sin IA: estabilizar, «Reducir ruido» (efecto, solo se ve al exportar) y «Quitar parpadeo».',
    missing: 'Un modelo de mejora o escalado de vídeo que quepa en 8 GB de VRAM, con licencia compatible.',
    alternative: { label: 'Estabilizar un clip', open: { to: 'inspector', tab: 'video', clip: 'video' } },
  },
  {
    id: 'color-palette', name: 'Paleta de colores con IA', category: 'color', icon: Palette, ai: false, featured: true,
    description: 'Ajuste automático del color de un clip.',
    keywords: ['color automático', 'balance de blancos', 'lut', 'igualar color', 'referencia'], status: 'partial',
    open: { to: 'inspector', tab: 'color', clip: 'video' },
    now: 'Color automático, igualar el color con otro clip del montaje, balance de blancos, LUT y ajustes de color (sin modelo de IA).',
    missing: 'Tomar la paleta de una imagen que no esté en el montaje (hoy la referencia tiene que ser un clip de la línea de tiempo).',
  },
  {
    id: 'ambient-music', name: 'Generación de música ambiental', category: 'generate', icon: Music4, ai: true, featured: true,
    description: 'Crear una música de fondo a partir de una descripción.',
    keywords: ['música', 'fondo'], status: 'needs_model', open: SHEET,
    missing: 'Un modelo local de generación de música. Muchos tienen licencia no comercial: hay que revisarla antes.',
  },
  {
    id: 'reframe', name: 'Reencuadre automático', category: 'compose', icon: Crop, ai: true, featured: true,
    description: 'Sigue las caras para pasar un vídeo horizontal a vertical o cuadrado sin perder a las personas.',
    keywords: ['vertical', 'caras', '9:16'], status: 'ready', tests: ['test_phase9b_faces.py'],
    open: { to: 'inspector', tab: 'video', clip: 'video' }, requires: [{ model: 'yunet-2023mar' }],
  },
  {
    id: 'tracking', name: 'Seguimiento de movimiento', category: 'compose', icon: Crosshair, ai: false, featured: true,
    description: 'Sigue un objeto del vídeo y le pega un título o un zoom.',
    keywords: ['seguimiento de superficies', 'tracking'], status: 'ready', tests: ['test_phase9_tracking.py'],
    open: { to: 'inspector', tab: 'video', clip: 'video' },
    missing: 'No sigue superficies con perspectiva (pantallas, carteles): solo la posición y el tamaño de un objeto.',
  },
  {
    id: 'multicam', name: 'Edición multicámara', category: 'video', icon: MonitorPlay, ai: false, featured: true,
    description: 'Sincronizar varias cámaras y cambiar de plano mientras se reproduce.',
    keywords: ['cámaras', 'ángulos', 'sincronizar'], status: 'ready', tests: ['test_multicam.py'],
    open: { to: 'inspector', tab: 'video', clip: 'video' },
  },
  {
    id: 'portrait', name: 'Recorte de retrato con IA', category: 'compose', icon: UserRound, ai: true, featured: true,
    description: 'Quitar el fondo de una persona sin croma.',
    keywords: ['fondo', 'segmentación'], status: 'needs_model', open: SHEET,
    missing: 'Un modelo de segmentación de personas para vídeo.',
    alternative: { label: 'Usar la clave de color (croma)', open: { to: 'inspector', tab: 'effects', clip: 'video' } },
  },
  {
    id: 'translate', name: 'Traducción con IA', category: 'captions', icon: Languages, ai: true, featured: true,
    description: 'Traducir los subtítulos a otro idioma.',
    status: 'ready', tests: ['test_translate.py'], open: { to: 'library', tab: 'captions' }, requires: [{ kind: 'llm' }],
    now: 'Subtítulos → Texto → «Traducir»: inglés, español, francés, portugués, italiano o alemán; guarda el SRT/VTT traducido o lo usa en el montaje.',
  },
  {
    id: 'face-mosaic', name: 'Mosaico facial con IA', category: 'compose', icon: ScanFace, ai: true, featured: true,
    description: 'Pixelar las caras automáticamente.',
    keywords: ['censurar', 'privacidad', 'pixelar'], status: 'ready', tests: ['test_phase13_local.py'],
    open: { to: 'inspector', tab: 'video', clip: 'video' }, requires: [{ model: 'yunet-2023mar' }],
    now: 'Inspector → Vídeo → «Caras: reencuadre y mosaico»: busca las caras y pixela las elegidas mientras se mueven (se ve al exportar).',
  },
  {
    id: 'object-remove', name: 'Eliminación de objetos con IA', category: 'compose', icon: Eraser, ai: true, featured: true,
    description: 'Borrar un objeto o persona del vídeo y rellenar el hueco.',
    status: 'needs_model', open: SHEET,
    missing: 'Un modelo de relleno de vídeo; los conocidos son pesados para una GPU de 8 GB, así que su viabilidad es dudosa.',
  },
  {
    id: 'sticker', name: 'Stickers generados por IA', category: 'generate', icon: Sticker, ai: true,
    description: 'Crear pegatinas a partir de una descripción.', status: 'needs_model', open: SHEET,
    missing: 'Un modelo de generación de imágenes.',
  },
  {
    id: 'voice-clone', name: 'Clonación de voz con IA', category: 'audio', icon: Mic, ai: true,
    description: 'Leer un texto con la voz de una persona.', status: 'needs_model', open: SHEET,
    missing: 'Un modelo de síntesis de voz. Hace falta el consentimiento de la persona cuya voz se usa, y los modelos libres suelen ser de uso no comercial.',
  },
  {
    id: 'ai-music', name: 'Música mediante IA', category: 'generate', icon: Music, ai: true,
    description: 'Componer una pieza musical con un modelo de IA.', status: 'needs_model', open: SHEET,
    missing: 'Un modelo local de generación de música con licencia compatible.',
  },
  {
    id: 'ai-image', name: 'Generación de imágenes con IA', category: 'generate', icon: ImagePlus, ai: true,
    description: 'Crear una imagen a partir de una descripción.', status: 'needs_model', open: SHEET,
    missing: 'Un modelo de difusión. Uno pequeño cabe en 8 GB; falta elegirlo y revisar su licencia.',
  },
  {
    id: 'screen-recorder', name: 'Grabador de pantalla', category: 'capture', icon: Monitor, ai: false,
    description: 'Grabar la pantalla y el micrófono para usarlos en el proyecto.', status: 'unavailable', open: SHEET,
    missing: 'La grabación. Es viable sin IA con FFmpeg o con la captura de Electron.',
  },
  {
    id: 'text-to-video', name: 'Texto a vídeo con IA', category: 'generate', icon: Video, ai: true,
    description: 'Generar un vídeo a partir de un texto.', status: 'unavailable', open: SHEET,
    missing: 'Los modelos de vídeo generativo no son viables en una GTX 1080 de 8 GB.',
  },
  {
    id: 'text-edit', name: 'Edición basada en texto', category: 'captions', icon: TextCursorInput, ai: true,
    description: 'Editar el vídeo como un documento: lo que se borra del texto se corta del montaje.',
    status: 'ready', tests: ['test_text_edit.py'], open: { to: 'library', tab: 'captions' }, requires: [{ kind: 'asr' }],
    now: 'En Subtítulos → «Cortar por texto»: clic en una palabra va a ese punto; Mayús+clic elige un tramo; Supr lo corta del montaje (todas las pistas, deshacible).',
  },
  {
    id: 'silence', name: 'Detección de silencios', category: 'automation', icon: AudioLines, ai: true,
    description: 'Encuentra pausas, muletillas y repeticiones y propone quitarlas; revisas cada corte antes de aplicarlo.',
    keywords: ['pausas', 'muletillas', 'limpiar'], status: 'ready', tests: ['test_analysis.py', 'test_phase9_versions.py'],
    open: { to: 'panel', panel: 'ai' }, requires: [{ kind: 'asr' }, { kind: 'llm', optional: true }],
  },
  {
    id: 'copywriting', name: 'Redacción de textos con IA', category: 'generate', icon: PenLine, ai: true,
    description: 'Ideas de títulos y textos para el vídeo.', status: 'partial', open: { to: 'library', tab: 'text' },
    requires: [{ kind: 'llm' }],
    now: 'El modelo de lenguaje local propone títulos y gráficos a partir de lo que se dice («Ideas de la IA»).',
    missing: 'Un redactor general (descripciones, guiones, publicaciones).',
  },
  {
    id: 'instant-cutter', name: 'Cortador instantáneo', category: 'video', icon: Scissors, ai: false,
    description: 'Marcar tramos de un vídeo largo con entrada y salida.', status: 'partial', open: { to: 'source' },
    now: 'Secciones con entrada (I) y salida (O) en el medio original, que se llevan a la línea de tiempo.',
    missing: 'Exportar el tramo directamente sin volver a codificarlo.',
  },
  {
    id: 'beat-sync', name: 'Sincronización de ritmo', category: 'automation', icon: Activity, ai: false,
    description: 'Cortar los clips al ritmo de la música.', keywords: ['beats', 'tempo', 'bpm', 'marcadores'], status: 'partial',
    tests: ['test_beats.py'], open: { to: 'inspector', tab: 'audio', clip: 'any' },
    now: 'Audio → «Ritmo» detecta el tempo y pone un marcador en cada tiempo (o cada 2, 4 u 8); los clips se ajustan a los marcadores al moverlos.',
    missing: 'Cortar y colocar los clips en los tiempos automáticamente.',
  },
  {
    id: 'instant-mode', name: 'Modo instantáneo', category: 'automation', icon: Zap, ai: true,
    description: 'Montar un vídeo automáticamente a partir de varios clips.', status: 'unavailable', open: SHEET,
    missing: 'El montaje automático a partir de varios clips.',
  },
  // ---- Herramientas del editor que no aparecen en la referencia ---------------------------------------------
  {
    id: 'subtitles', name: 'Subtítulos automáticos', category: 'captions', icon: Captions, ai: true,
    description: 'Transcribe la voz con Whisper en local y crea subtítulos editables con estilos.',
    keywords: ['transcripción', 'whisper'], status: 'ready', tests: ['test_api_subtitles.py', 'test_captions.py'],
    open: { to: 'library', tab: 'captions' }, requires: [{ kind: 'asr' }],
  },
  {
    id: 'proofread', name: 'Revisión ortográfica', category: 'captions', icon: SpellCheck, ai: true,
    description: 'Revisa la ortografía de los subtítulos y propone correcciones.', status: 'ready',
    tests: ['test_phase10b_proofread.py'], open: { to: 'library', tab: 'captions' }, requires: [{ kind: 'llm', optional: true }],
  },
  {
    id: 'voice-clean', name: 'Limpieza de voz con IA', category: 'audio', icon: AudioWaveform, ai: true,
    description: 'Quita el ruido de fondo de la voz con DeepFilterNet, con comparación antes/después.',
    keywords: ['ruido', 'denoise'], status: 'ready', tests: ['test_phase9b_denoise.py'],
    open: { to: 'inspector', tab: 'audio', clip: 'any' }, requires: [{ model: 'deepfilternet3-0.5.6' }],
  },
  {
    id: 'speakers', name: 'Separación de hablantes', category: 'captions', icon: Users, ai: true,
    description: 'Distingue quién habla en cada subtítulo.', status: 'ready', tests: ['test_phase9b_diarization.py'],
    open: { to: 'library', tab: 'captions' }, requires: [{ model: 'diarization-pyannote3-campplus' }],
  },
  {
    id: 'ducking', name: 'Música bajo la voz', category: 'audio', icon: SlidersVertical, ai: false,
    description: 'Baja la música automáticamente mientras alguien habla.', keywords: ['ducking'], status: 'ready',
    tests: ['test_api_audio.py'], open: { to: 'inspector', tab: 'audio' },
  },
  {
    id: 'voice-fx', name: 'Cambiador de voz', category: 'audio', icon: Mic, ai: false,
    description: 'Voz grave o aguda, ardilla, monstruo, robot, teléfono, radio o eco, sin cambiar la duración.',
    keywords: ['efectos de voz', 'voice changer', 'tono'], status: 'ready', tests: ['test_voice_fx.py'],
    open: { to: 'inspector', tab: 'audio', clip: 'any' },
  },
  {
    id: 'mixer', name: 'Mezclador y ecualizador', category: 'audio', icon: SlidersVertical, ai: false,
    description: 'Volumen, panorámica, silencio y solo por pista con medidores en vivo, y ecualizador paramétrico por clip.',
    keywords: ['mezcla', 'panorámica', 'ecualizador', 'eq', 'medidores'], status: 'ready', tests: ['test_audio_eq_pan.py'],
    open: { to: 'inspector', tab: 'audio' },
  },
  {
    id: 'loudness', name: 'Volumen estándar (LUFS)', category: 'audio', icon: Gauge, ai: false,
    description: 'Mide la sonoridad y la normaliza al exportar para YouTube, podcast o televisión.', keywords: ['normalizar'],
    status: 'ready', tests: ['test_audio.py'], open: { to: 'inspector', tab: 'audio' },
  },
  {
    id: 'stabilize', name: 'Estabilizar', category: 'video', icon: Vibrate, ai: false,
    description: 'Reduce el temblor de la cámara de un clip.', status: 'ready', tests: ['test_phase10_tools.py'],
    open: { to: 'inspector', tab: 'video', clip: 'video' },
  },
  {
    id: 'reverse', name: 'Reproducir al revés', category: 'video', icon: Rewind, ai: false,
    description: 'Invierte un clip con su sonido.', status: 'ready', tests: ['test_phase10_tools.py'],
    open: { to: 'inspector', tab: 'video', clip: 'video' },
  },
  {
    id: 'versions', name: 'Versiones del montaje', category: 'project', icon: GitBranch, ai: true,
    description: 'Guarda versiones y genera una versión corta o limpia del montaje sin tocar el original.', status: 'ready',
    tests: ['test_phase9_versions.py'], open: { to: 'panel', panel: 'versions' }, requires: [{ kind: 'asr' }],
  },
  {
    id: 'ai-comments', name: 'Comentarios con IA', category: 'project', icon: MessageSquareText, ai: true,
    description: 'Escribe comentarios en la línea de tiempo y la IA los convierte en cambios que revisas.', status: 'ready',
    tests: ['test_phase7_feedback.py', 'test_phase7_api.py'], open: { to: 'panel', panel: 'comments' },
    requires: [{ kind: 'llm', optional: true }],
  },
  {
    id: 'batch-export', name: 'Exportar en varios formatos', category: 'export', icon: Layers, ai: false,
    description: 'Exporta a la vez en varios formatos (vídeo, GIF o solo audio), con verificación de cada archivo.',
    status: 'ready', tests: ['test_phase10_export.py', 'test_export_e1.py', 'test_export_e2.py', 'test_export_e3.py', 'test_export_e4.py'], open: { to: 'export' },
  },
  {
    id: 'chapters', name: 'Capítulos', category: 'export', icon: Bookmark, ai: false,
    description: 'Cada marcador abre un capítulo en el archivo exportado.', status: 'ready', tests: ['test_phase10b.py'],
    open: { to: 'export' },
  },
]

export const FEATURED = TOOLS.filter((t) => t.featured)
