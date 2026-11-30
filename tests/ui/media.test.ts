import { describe, expect, it } from 'vitest'
import type { MediaItem, ProbeInfo } from '../../app/ui/src/api/types'
import { derivedSummary, describe as describeMedia, durationLabel, fileName, formatFps } from '../../app/ui/src/shared/media'

const probe: ProbeInfo = {
  kind: 'video',
  container: 'mov,mp4',
  size_bytes: 1,
  duration: 1_411_200_000,
  video: { codec: 'h264', width: 1920, height: 1080, pix_fmt: 'yuv420p', fps: { num: 30000, den: 1001 }, rotation: 0 },
  audio: { codec: 'aac', channels: 2, sample_rate: 48000 },
  needs_proxy: false,
  proxy_reason: null,
}

function item(over: Partial<MediaItem> = {}): MediaItem {
  return {
    id: 'm1', path: 'D:\\videos\\clip.mp4', kind: 'video', fingerprint: 'f', duration: 1_411_200_000,
    probe, online: true, playable: true, derived: { thumbs: { state: 'ready' } }, ...over,
  }
}

describe('presentación de medios', () => {
  it('describe metadatos', () => {
    expect(describeMedia(probe)).toBe('1920×1080 · 29,97 fps · H264 · AAC estéreo · 48 kHz')
    expect(formatFps({ num: 25, den: 1 })).toBe('25')
  })

  it('duración como timecode con los fps del medio', () => {
    expect(durationLabel(item())).toBe('00:00:01:29')
    expect(durationLabel(item({ duration: undefined }))).toBe('Imagen')
  })

  it('nombre de archivo en rutas Windows y POSIX', () => {
    expect(fileName('D:\\a\\b.mkv')).toBe('b.mkv')
    expect(fileName('/x/y.wav')).toBe('y.wav')
  })

  it('resume el estado de los derivados por prioridad', () => {
    expect(derivedSummary(item())).toBeNull()
    expect(derivedSummary(item({ online: false }))?.tone).toBe('bad')
    expect(derivedSummary(item({ derived: { proxy: { state: 'running', progress: 0.42 } } }))?.text).toBe('Proxy 42 %')
    const failed = derivedSummary(item({
      derived: {
        proxy: { state: 'running', progress: 0.1 },
        thumbs: { state: 'failed', error: { code: 'x', user_message: 'FFmpeg falló' } },
      },
    }))
    expect(failed).toEqual({ text: 'Miniaturas: FFmpeg falló', tone: 'bad', kind: 'thumbs' })
  })
})
