import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, Pause, Play } from 'lucide-react'
import { mediaUrl } from '../../api/client'
import type { MediaItem } from '../../api/types'
import { describeMediaError, reportFailure } from '../../shared/diagnostics'
import { useScreenActive } from '../../shared/screen'
import { derivedSummary, describe, fileName, mediaRate } from '../../shared/media'
import { flicksToSeconds, formatTimecode, secondsToFlicks } from '../../shared/timebase'
import type { WaveMark } from './highlights'
import { SourcePanel } from './SourcePanel'
import { Waveform } from './Waveform'

/** Visor de un medio de la biblioteca: reproducción, búsqueda por fotograma y código de tiempo. */
export function Viewer({ item }: { item: MediaItem | null }) {
  if (!item) return <section className="viewer empty muted">Selecciona un medio de la biblioteca para verlo.</section>
  if (item.kind === 'image') {
    return (
      <section className="viewer">
        <div className="stage">
          <img src={mediaUrl(item.id, 'stream')} alt={fileName(item.path)} />
        </div>
        <ViewerInfo item={item} />
      </section>
    )
  }
  if (!item.playable) {
    const s = derivedSummary(item)
    return (
      <section className="viewer">
        <div className="stage muted">
          {item.online
            ? `Preparando una copia reproducible (${item.probe.proxy_reason}). ${s?.text ?? ''}`
            : 'No se encuentra el archivo original.'}
        </div>
        <ViewerInfo item={item} />
      </section>
    )
  }
  return <Player key={item.id} item={item} />
}

function Player({ item }: { item: MediaItem }) {
  const el = useRef<HTMLVideoElement & HTMLAudioElement>(null)
  const [playing, setPlaying] = useState(false)
  const [time, setTime] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const rate = mediaRate(item.probe)
  const fps = rate.num / rate.den
  const duration = item.duration ? flicksToSeconds(item.duration) : 0
  const hasWave = item.derived.waveform?.state === 'ready'
  const [marks, setMarks] = useState<WaveMark[]>([])
  const [noteMarks, setNoteMarks] = useState<WaveMark[]>([]) // notas (etapa 4), aparte de los destacados (etapa 3)
  const allMarks = useMemo(() => (noteMarks.length ? [...marks, ...noteMarks] : marks), [marks, noteMarks])
  // Fin de la reproducción de un tramo (previsualizar un momento): al llegar, se pausa. Cualquier búsqueda o pausa del
  // usuario lo anula.
  const stopAt = useRef<number | null>(null)

  const stopIfDone = (v: HTMLMediaElement) => {
    if (stopAt.current !== null && v.currentTime >= stopAt.current) {
      stopAt.current = null
      v.pause()
    }
  }

  // Actualiza el tiempo con cada fotograma mostrado (más preciso que timeupdate).
  useEffect(() => {
    const v = el.current
    if (!v) return
    let handle = 0
    const tick = () => {
      setTime(v.currentTime)
      stopIfDone(v)
      handle = requestAnimationFrame(tick)
    }
    handle = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(handle)
  }, [])

  const seek = useCallback(
    (seconds: number) => {
      const v = el.current
      stopAt.current = null
      if (v) v.currentTime = Math.max(0, Math.min(duration, seconds))
    },
    [duration],
  )

  /** Reproduce de `from` a `to` (segundos) y se para sola al llegar. */
  const playRange = useCallback(
    (from: number, to: number) => {
      const v = el.current
      if (!v) return
      v.currentTime = Math.max(0, Math.min(duration, from))
      stopAt.current = Math.min(duration, to)
      void v.play()
    },
    [duration],
  )

  const step = useCallback(
    (frames: number) => {
      const v = el.current
      if (!v) return
      v.pause()
      const frame = Math.floor(v.currentTime * fps + 1e-6) + frames
      // +1 % de fotograma para caer dentro del fotograma deseado y no en su borde.
      seek((frame + 0.01) / fps)
    },
    [fps, seek],
  )

  const toggle = useCallback(() => {
    const v = el.current
    if (!v) return
    if (v.paused) void v.play()
    else v.pause()
  }, [])

  const screenActive = useScreenActive()
  useEffect(() => {
    if (!screenActive) {
      el.current?.pause()
      return
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return
      if (e.code === 'Space') toggle()
      else if (e.key === 'ArrowLeft') step(e.shiftKey ? -Math.round(fps) : -1)
      else if (e.key === 'ArrowRight') step(e.shiftKey ? Math.round(fps) : 1)
      else if (e.key === 'Home') seek(0)
      else if (e.key === 'End') seek(duration)
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toggle, step, seek, fps, duration, screenActive])

  const common = {
    ref: el,
    src: mediaUrl(item.id, 'stream'),
    preload: 'auto' as const,
    onPlay: () => setPlaying(true),
    onPause: () => {
      stopAt.current = null
      setPlaying(false)
      setTime(el.current?.currentTime ?? 0)
    },
    onEnded: () => {
      stopAt.current = null
      setPlaying(false)
    },
    // Respaldo del bucle por fotograma: requestAnimationFrame se detiene si la ventana no está visible.
    onTimeUpdate: () => {
      const v = el.current
      if (!v) return
      setTime(v.currentTime)
      stopIfDone(v)
    },
    onSeeked: () => setTime(el.current?.currentTime ?? 0),
    onError: (e: React.SyntheticEvent<HTMLMediaElement>) => {
      setError('El visor no pudo reproducir este archivo. El fallo quedó registrado (Diagnóstico → Fallos y prueba).')
      const d = describeMediaError(e.currentTarget)
      reportFailure({ source: 'player', message: d.message, code: 'player.media_error', context: { ...d.context, media: item.path, viewer: 'medio original' } })
    },
  }

  return (
    <section className="viewer">
      <div className="stage" onClick={toggle}>
        {item.kind === 'video' ? <video {...common} /> : <audio {...common} />}
        {item.kind === 'audio' && <span className="audio-label">{fileName(item.path)}</span>}
        {error && <div className="banner error">{error}</div>}
      </div>
      <div className="transport">
        <button className="btn-icon" onClick={() => step(-1)} title="Fotograma anterior (←)" aria-label="Fotograma anterior">
          <ChevronLeft size={16} aria-hidden />
        </button>
        <button className="primary play btn-icon" onClick={toggle} title="Reproducir / pausar (Espacio)" aria-label={playing ? 'Pausar' : 'Reproducir'}>
          {playing ? <Pause size={16} aria-hidden /> : <Play size={16} aria-hidden />}
        </button>
        <button className="btn-icon" onClick={() => step(1)} title="Fotograma siguiente (→)" aria-label="Fotograma siguiente">
          <ChevronRight size={16} aria-hidden />
        </button>
        <span className="timecode" aria-label="Tiempo actual">
          {formatTimecode(secondsToFlicks(time), rate)}
        </span>
        <input
          type="range"
          className="scrub"
          min={0}
          max={duration}
          step={1 / fps}
          value={Math.min(time, duration)}
          onChange={(e) => seek(Number(e.target.value))}
          aria-label="Posición"
        />
        <span className="timecode muted" aria-label="Duración">
          {item.duration != null ? formatTimecode(item.duration, rate) : '--'}
        </span>
      </div>
      {hasWave && <Waveform mediaId={item.id} duration={duration} current={time} onSeek={seek} marks={allMarks} />}
      <ViewerInfo item={item} />
      <SourcePanel item={item} time={time} seek={seek} playRange={playRange} onMarks={setMarks} onNoteMarks={setNoteMarks} />
    </section>
  )
}

function ViewerInfo({ item }: { item: MediaItem }) {
  return (
    <div className="viewer-info small muted">
      <span title={item.path}>{fileName(item.path)}</span> · {describe(item.probe)}
      {item.probe.needs_proxy && item.playable && ' · reproduciendo proxy de edición'}
    </div>
  )
}
