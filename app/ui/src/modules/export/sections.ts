// Qué controles muestra la ventana de exportación con cada formato (sale de la matriz de formatos del servicio) y la
// línea de resumen. Lógica pura: se prueba sin la ventana.

export interface FormatInfo {
  id: string
  label: string
  kind: 'video' | 'gif' | 'audio'
  /** Códecs de vídeo; `alpha`: guarda transparencia; `intermediate`: ProRes, DNxHR o CineForm (sin tasa fija). */
  codecs: { id: string; label: string; alpha?: boolean; intermediate?: boolean }[]
  subtitle_track: boolean
  chapters: boolean
  /** Códec de audio del formato (aac, libopus, libmp3lame, pcm_s16le, flac) o null (GIF). */
  audio?: string | null
}

export interface Controls {
  /** Elegir codificador: solo si el formato admite más de uno (MP4, MOV, MKV). */
  encoder: boolean
  /** Resolución, fps, calidad y encuadre: todo lo que lleva imagen (también el GIF). */
  video: boolean
  /** Tasa de bits fija: vídeo comprimido (ni el GIF ni los intermedios la usan). */
  bitrate: boolean
  /** Fondo transparente: solo con un códec que la guarda (ProRes 4444, VP9). */
  alpha: boolean
  /** Aviso de intermedio: para seguir editando, pesa mucho. */
  intermediate: boolean
  /** Sonoridad, frecuencia y canales: todo lo que lleva sonido (el GIF no). */
  audio: boolean
  /** Tasa del audio: solo los formatos con pérdida (AAC, MP3, Opus); WAV y FLAC no la usan. */
  audioBitrate: boolean
  /** 44 100 Hz: todos menos Opus (WebM), que solo admite 48 000. */
  rate44: boolean
  /** Subtítulos grabados en la imagen. */
  burn: boolean
  /** Pista de subtítulos seleccionable. */
  track: boolean
  chapters: boolean
  /** Exportación por segmentos con caché (solo MP4). */
  segments: boolean
}

const LOSSY_AUDIO = ['aac', 'libmp3lame', 'libopus']

/** Los controles visibles con un formato y el codificador elegido (si el formato no lo admite, cuenta el suyo). */
export function controlsFor(format: FormatInfo | undefined, encoder = ''): Controls {
  const kind = format?.kind ?? 'video'
  const codec = format?.codecs.find((c) => c.id === encoder) ?? format?.codecs[0]
  const audio = kind !== 'gif'
  return {
    encoder: (format?.codecs.length ?? 0) > 1,
    video: kind !== 'audio',
    bitrate: kind === 'video' && !codec?.intermediate,
    alpha: !!codec?.alpha,
    intermediate: !!codec?.intermediate,
    audio,
    audioBitrate: audio && LOSSY_AUDIO.includes(format?.audio ?? ''),
    rate44: audio && format?.audio !== 'libopus',
    burn: kind !== 'audio',
    track: !!format?.subtitle_track,
    chapters: !!format?.chapters,
    segments: format?.id === 'mp4',
  }
}

const QUALITY_TEXT: Record<string, string> = { high: 'calidad alta', medium: 'calidad media', low: 'calidad baja' }

export interface Summary {
  format: FormatInfo | undefined
  encoder: string
  width: number
  height: number
  fps: string
  quality: string
  bitrateKbps: number | null
  duration: string
  /** Con fondo transparente (ProRes pasa a 4444). */
  alpha?: boolean
}

/** «MP4 · H.264 (CPU) · 1280×720 · 30 fps · calidad alta · 10,00 s»: lo que saldrá, en una línea. */
export function summaryText(s: Summary): string {
  const f = s.format
  if (!f) return ''
  const name = f.label.split(' (')[0]
  if (f.kind === 'audio') return [name, 'solo audio', s.duration].join(' · ')
  const codec = f.codecs.find((c) => c.id === s.encoder) ?? f.codecs[0]
  const rate = f.kind === 'video' && s.bitrateKbps && !codec?.intermediate ? `${s.bitrateKbps} kb/s` : QUALITY_TEXT[s.quality] ?? ''
  let codecName = codec?.label.split(' · ')[0]
  if (s.alpha && codec?.id === 'prores_ks') codecName = codecName?.replace('422', '4444')
  return [name, codecName, `${s.width}×${s.height}`, s.fps, rate, s.alpha ? 'fondo transparente' : '', s.duration]
    .filter(Boolean)
    .join(' · ')
}
