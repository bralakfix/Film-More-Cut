import { describe, expect, it } from 'vitest'
import { controlsFor, summaryText, type FormatInfo } from '../../app/ui/src/modules/export/sections'

// Como los da /api/export/options (la matriz de render/profiles.py).
const H264 = [
  { id: 'libx264', label: 'H.264 (CPU) · mejor calidad por tamaño' },
  { id: 'libx265', label: 'H.265 (CPU) · archivos más pequeños, lento' },
  { id: 'h264_nvenc', label: 'H.264 (GPU NVIDIA) · rápido' },
  { id: 'hevc_nvenc', label: 'H.265 (GPU NVIDIA) · rápido, archivos pequeños' },
]
const MOV_CODECS = [
  ...H264,
  { id: 'prores_ks', label: 'ProRes 422 (CPU) · para seguir editando', alpha: true, intermediate: true },
  { id: 'dnxhd', label: 'DNxHR (CPU) · para seguir editando', intermediate: true },
]
const F: Record<string, FormatInfo> = {
  mp4: { id: 'mp4', label: 'MP4 (H.264/H.265)', kind: 'video', codecs: H264, subtitle_track: true, chapters: true, audio: 'aac' },
  mov: { id: 'mov', label: 'MOV (QuickTime)', kind: 'video', codecs: MOV_CODECS, subtitle_track: true, chapters: true, audio: 'aac' },
  mkv: { id: 'mkv', label: 'MKV (Matroska, H.264/H.265)', kind: 'video', codecs: H264, subtitle_track: true, chapters: true },
  webm: { id: 'webm', label: 'WebM (VP9 + Opus, por CPU)', kind: 'video', codecs: [{ id: 'libvpx-vp9', label: 'VP9 (CPU)', alpha: true }], subtitle_track: true, chapters: false, audio: 'libopus' },
  gif: { id: 'gif', label: 'GIF animado (sin sonido)', kind: 'gif', codecs: [{ id: 'gif', label: 'GIF (paleta de 256 colores)' }], subtitle_track: false, chapters: false, audio: null },
  mp3: { id: 'mp3', label: 'MP3 (solo audio)', kind: 'audio', codecs: [], subtitle_track: false, chapters: false, audio: 'libmp3lame' },
  wav: { id: 'wav', label: 'WAV (solo audio, sin pérdida)', kind: 'audio', codecs: [], subtitle_track: false, chapters: false, audio: 'pcm_s16le' },
}

describe('controles de la ventana según el formato', () => {
  it('MP4: todo, incluidos codificador, capítulos y segmentos', () => {
    expect(controlsFor(F.mp4, 'libx264')).toEqual({
      encoder: true, video: true, bitrate: true, alpha: false, intermediate: false, audio: true, audioBitrate: true, rate44: true,
      burn: true, track: true, chapters: true, segments: true,
    })
  })

  it('MKV: como MP4 pero sin segmentos (solo se pegan en MP4)', () => {
    expect(controlsFor(F.mkv)).toMatchObject({ encoder: true, chapters: true, segments: false })
  })

  it('WebM: VP9 fijo, sin codificador ni capítulos', () => {
    expect(controlsFor(F.webm, 'libx264')).toMatchObject({ encoder: false, video: true, bitrate: true, track: true, chapters: false, segments: false })
    // VP9 guarda transparencia aunque el codificador elegido para MP4 fuera otro; Opus no admite 44 100 Hz.
    expect(controlsFor(F.webm, 'libx264')).toMatchObject({ alpha: true, rate44: false, audioBitrate: true })
  })

  it('GIF: imagen sin sonido, sin tasa de bits ni pista de subtítulos', () => {
    expect(controlsFor(F.gif)).toEqual({
      encoder: false, video: true, bitrate: false, alpha: false, intermediate: false, audio: false, audioBitrate: false, rate44: false,
      burn: true, track: false, chapters: false, segments: false,
    })
  })

  it('MP3: solo audio, desaparece todo lo de imagen', () => {
    expect(controlsFor(F.mp3)).toEqual({
      encoder: false, video: false, bitrate: false, alpha: false, intermediate: false, audio: true, audioBitrate: true, rate44: true,
      burn: false, track: false, chapters: false, segments: false,
    })
  })

  it('WAV: sin tasa del audio (sin pérdida)', () => {
    expect(controlsFor(F.wav)).toMatchObject({ audio: true, audioBitrate: false, rate44: true })
  })

  it('MOV con ProRes: transparencia y aviso de intermedio, sin tasa fija; con DNxHR, sin transparencia', () => {
    expect(controlsFor(F.mov, 'prores_ks')).toMatchObject({ encoder: true, alpha: true, intermediate: true, bitrate: false })
    expect(controlsFor(F.mov, 'dnxhd')).toMatchObject({ alpha: false, intermediate: true, bitrate: false })
    expect(controlsFor(F.mov, 'hevc_nvenc')).toMatchObject({ alpha: false, intermediate: false, bitrate: true })
  })

  it('sin la matriz cargada, nada que dependa de ella', () => {
    expect(controlsFor(undefined)).toMatchObject({ encoder: false, track: false, chapters: false, segments: false })
  })
})

describe('línea de resumen', () => {
  const base = { encoder: 'libx264', width: 1280, height: 720, fps: '30 fps', quality: 'high', bitrateKbps: null, duration: '10,00 s' }

  it('vídeo con calidad o con tasa fija', () => {
    expect(summaryText({ ...base, format: F.mp4 })).toBe('MP4 · H.264 (CPU) · 1280×720 · 30 fps · calidad alta · 10,00 s')
    expect(summaryText({ ...base, format: F.mp4, encoder: 'hevc_nvenc', bitrateKbps: 8000 })).toBe(
      'MP4 · H.265 (GPU NVIDIA) · 1280×720 · 30 fps · 8000 kb/s · 10,00 s',
    )
  })

  it('el codificador del formato aunque el elegido sea otro; el GIF no usa tasa de bits', () => {
    expect(summaryText({ ...base, format: F.webm })).toBe('WebM · VP9 (CPU) · 1280×720 · 30 fps · calidad alta · 10,00 s')
    expect(summaryText({ ...base, format: F.gif, bitrateKbps: 8000 })).toBe(
      'GIF animado · GIF (paleta de 256 colores) · 1280×720 · 30 fps · calidad alta · 10,00 s',
    )
  })

  it('con transparencia ProRes pasa a 4444; un intermedio no usa tasa fija', () => {
    expect(summaryText({ ...base, format: F.mov, encoder: 'prores_ks', alpha: true })).toBe(
      'MOV · ProRes 4444 (CPU) · 1280×720 · 30 fps · calidad alta · fondo transparente · 10,00 s',
    )
    expect(summaryText({ ...base, format: F.mov, encoder: 'dnxhd', bitrateKbps: 8000 })).toBe(
      'MOV · DNxHR (CPU) · 1280×720 · 30 fps · calidad alta · 10,00 s',
    )
  })

  it('solo audio', () => {
    expect(summaryText({ ...base, format: F.mp3 })).toBe('MP3 · solo audio · 10,00 s')
    expect(summaryText({ ...base, format: undefined })).toBe('')
  })
})
