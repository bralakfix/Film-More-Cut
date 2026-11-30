import { memo, useEffect, useRef, useState } from 'react'
import {
  ArrowLeftRight, Contrast, Focus, Group, Layers, Link, Palette, RotateCw, SlidersHorizontal, Snowflake, VolumeX, type LucideIcon,
} from 'lucide-react'
import { mediaUrl } from '../../api/client'
import type { Clip, MediaItem, Track } from '../../api/types'
import { AUTOMATION_PARAMS, type Automation, type AutomationParam, valueAt } from '../../render/automation'
import { isGraded } from '../../render/playerMath'
import { fileName } from '../../shared/media'
import { maxPeak } from '../../shared/peaks'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'
import { formatSpeed } from '../keyframes/helpers'
import { flicksToPx } from './math'
import { THUMB_COUNT, thumbAspect, thumbSegments } from './thumbs'

const BADGE = 11

/** Marca de icono sobre el clip; el significado va en el title y en el nombre accesible. */
function Badge({ cls, title, icon: Icon }: { cls: string; title: string; icon: LucideIcon }) {
  return (
    <span className={`clip-badge ${cls}`} title={title} role="img" aria-label={title}>
      <Icon size={BADGE} aria-hidden />
    </span>
  )
}

/** Picos de un medio y su máximo de referencia. El máximo se calcula una vez por medio (A9-P3): recorrer los picos de un
 * medio de 2 h en cada clip y en cada cambio de zoom costaba ~425 ms con 500 clips. */
export interface Peaks {
  peaks: number[]
  max: number
}

const peaksCache = new Map<string, Promise<Peaks>>()

export function loadPeaks(mediaId: string): Promise<Peaks> {
  let p = peaksCache.get(mediaId)
  if (!p) {
    p = fetch(mediaUrl(mediaId, 'waveform'))
      .then((r) => (r.ok ? r.json() : { peaks: [] }))
      .then((d: { peaks: number[] }) => ({ peaks: d.peaks, max: maxPeak(d.peaks, 0.05) }))
      .catch(() => ({ peaks: [], max: 0.05 }))
    peaksCache.set(mediaId, p)
  }
  return p
}

/** Forma de onda del tramo de origen que muestra el clip. */
function ClipWave({ mediaId, sourceIn, duration, widthPx }: { mediaId: string; sourceIn: number; duration: number; widthPx: number }) {
  const ref = useRef<HTMLCanvasElement>(null)
  const [data, setData] = useState<Peaks | null>(null)

  useEffect(() => {
    let alive = true
    void loadPeaks(mediaId).then((p) => alive && setData(p))
    return () => {
      alive = false
    }
  }, [mediaId])

  useEffect(() => {
    const canvas = ref.current
    if (!canvas || !data?.peaks.length) return
    const { peaks, max } = data
    const w = Math.min(Math.max(1, Math.round(widthPx)), 3000)
    const h = 40
    canvas.width = w
    canvas.height = h
    const ctx = canvas.getContext('2d')!
    ctx.clearRect(0, 0, w, h)
    ctx.fillStyle = 'rgba(255,255,255,0.55)'
    const perSecond = 100
    const first = (sourceIn / F) * perSecond
    const span = (duration / F) * perSecond
    for (let x = 0; x < w; x++) {
      const from = Math.floor(first + (x / w) * span)
      const to = Math.max(from + 1, Math.floor(first + ((x + 1) / w) * span))
      let p = 0
      for (let i = from; i < to && i < peaks.length; i++) p = Math.max(p, peaks[i])
      const bar = (p / max) * (h / 2 - 1)
      ctx.fillRect(x, h / 2 - bar, 1, Math.max(1, bar * 2))
    }
  }, [data, sourceIn, duration, widthPx])

  return <canvas ref={ref} className="clip-wave" />
}

/** Curva de volumen (keyframes) dibujada sobre el clip: 0 dB queda a un 70 % de la altura; los dB negativos bajan. */
function VolumeCurve({ points, duration, widthPx }: { points: { t: number; v: number }[]; duration: number; widthPx: number }) {
  const h = 40
  const w = Math.max(2, widthPx)
  const y = (db: number) => h - ((Math.min(12, Math.max(-36, db)) + 36) / 48) * h
  const samples = Math.min(200, Math.max(2, Math.round(w / 3)))
  const path = Array.from({ length: samples + 1 }, (_, i) => {
    const t = (i / samples) * duration
    return `${i ? 'L' : 'M'}${((i / samples) * w).toFixed(1)},${y(valueAt(points, t)).toFixed(1)}`
  }).join(' ')
  return (
    <svg className="clip-volume-curve" viewBox={`0 0 ${w} ${h}`} width={w} height={h} preserveAspectRatio="none" aria-hidden>
      <line x1={0} x2={w} y1={y(0)} y2={y(0)} className="zero" />
      <path d={path} />
    </svg>
  )
}

interface Props {
  clip: Clip
  track: Track
  media: MediaItem | undefined
  zoom: number
  selected: boolean
  /** Posición/duración mostradas mientras se arrastra (la operación real se confirma al soltar). */
  override?: { start: number; duration: number; sourceIn: number; invalid?: boolean }
  onPointerDown: (e: React.PointerEvent, clip: Clip, track: Track) => void
  onTrimDown: (e: React.PointerEvent, clip: Clip, track: Track, edge: 'start' | 'end') => void
  onContextMenu: (e: React.MouseEvent, clip: Clip, track: Track) => void
  /** Doble clic sobre un clip compuesto: abrirlo. */
  onOpen?: (clipId: string) => void
}

export const ClipView = memo(function ClipView({ clip, track, media, zoom, selected, override, onPointerDown, onTrimDown, onContextMenu, onOpen }: Props) {
  const start = override?.start ?? clip.timeline_start
  const duration = override?.duration ?? clip.duration
  const sourceIn = override?.sourceIn ?? clip.source_in ?? 0
  const left = flicksToPx(start, zoom)
  const width = Math.max(2, flicksToPx(duration, zoom))
  const isScene = !!clip.scene
  // En una pista de sonido, un vídeo es su audio separado: se dibuja como audio (forma de onda, sin miniaturas).
  const onSound = ['audio', 'music', 'voice'].includes(track.kind)
  const isCompound = !!clip.sequence
  const kind = isScene ? 'graphics' : isCompound ? 'compound' : onSound ? 'audio' : (media?.kind ?? 'video')
  const thumbsReady = media?.derived.thumbs?.state === 'ready' && kind === 'video'
  const params = clip.params ?? {}
  const style: React.CSSProperties = { left, width }
  const thumbs = thumbsReady && media?.duration ? thumbSegments(sourceIn, duration, media.duration, width) : []
  const name = isScene ? (clip.name ?? 'Gráfico') : isCompound ? (clip.name ?? 'Clip compuesto') : media ? fileName(media.path) : 'Clip'
  const hasAudio = kind === 'audio' || (kind === 'video' && !!media?.probe.audio)
  const auto = clip.automation as Automation | undefined
  const volumePoints = auto?.volume_db
  const speedLabel = formatSpeed(clip)
  const frozen = speedLabel === 'congelado'
  const graded = isGraded((params as Record<string, unknown>).color)
  const processed = ['highpass_hz', 'lowpass_hz', 'hum_hz', 'denoise_db', 'eq_low_db', 'eq_mid_db', 'eq_high_db'].some((k) => typeof params[k] === 'number' && params[k] !== 0) || (typeof params.comp_ratio === 'number' && params.comp_ratio > 1) || (Array.isArray(params.eq_bands) && params.eq_bands.length > 0) || typeof params.voice_fx === 'string'
  const diamonds = (Object.entries(auto ?? {}) as [AutomationParam, { t: number }[] | undefined][]).flatMap(([param, pts]) =>
    (pts ?? []).map((p) => ({ key: `${param}-${p.t}`, t: p.t, label: AUTOMATION_PARAMS[param].label })),
  )

  return (
    <div
      className={['clip', kind, selected ? 'selected' : '', override?.invalid ? 'invalid' : '', track.locked ? 'locked' : ''].join(' ')}
      style={style}
      title={`${name}${isCompound ? ' (clip compuesto: doble clic para editar lo de dentro)' : ''}\nClic para seleccionar · arrastra para mover · bordes para recortar · clic derecho: más opciones`}
      data-clip-id={clip.id}
      onDoubleClick={isCompound && onOpen ? () => onOpen(clip.id) : undefined}
      onPointerDown={(e) => onPointerDown(e, clip, track)}
      onContextMenu={(e) => onContextMenu(e, clip, track)}
    >
      {thumbs.length > 0 && media && (
        <div className="clip-thumbs" aria-hidden>
          {thumbs.map((seg) => (
            <div key={seg.index} className="clip-thumb" style={{ left: seg.left, width: seg.width }}>
              <i
                style={{
                  aspectRatio: thumbAspect(media.probe.video),
                  backgroundImage: `url("${mediaUrl(media.id, 'thumbs')}")`,
                  backgroundSize: `${THUMB_COUNT * 100}% 100%`,
                  backgroundPositionX: `${(seg.index / (THUMB_COUNT - 1)) * 100}%`,
                }}
              />
            </div>
          ))}
        </div>
      )}
      {kind === 'audio' && media && (
        <ClipWave mediaId={media.id} sourceIn={sourceIn} duration={duration} widthPx={width} />
      )}
      {volumePoints && volumePoints.length > 0 && <VolumeCurve points={volumePoints} duration={duration} widthPx={width} />}
      <span className="clip-label">
        {isCompound && <Badge cls="compound" title="Clip compuesto (secuencia anidada)" icon={Layers} />}
        {name}
        {speedLabel && (
          <span className={`clip-badge ${frozen ? 'freeze' : 'speed'}`}>
            {frozen ? (
              <>
                <Snowflake size={BADGE} aria-hidden /> congelado
              </>
            ) : (
              speedLabel
            )}
          </span>
        )}
        {graded && <Badge cls="color" title="Tiene corrección de color" icon={Palette} />}
        {clip.origin === 'ai_suggested' && <span className="clip-badge ai" title="Sugerido por la IA">IA</span>}
        {Array.isArray(params.effects) && params.effects.length > 0 && <span className="clip-badge fx" title="Tiene efectos">fx</span>}
        {!!params.track_matte && (
          <span className="clip-badge fx" title="Máscara de pista: se recorta con la pista de encima (se ve al exportar y con «Renderizar»)">Máscara</span>
        )}
        {typeof (params.multicam as { angle?: number } | undefined)?.angle === 'number' && (
          <span className="clip-badge fx" title="Multicámara: cámara que se ve en este trozo">Cám {(params.multicam as { angle: number }).angle + 1}</span>
        )}
        {params.mask ? <Badge cls="fx" title="Tiene máscara" icon={Contrast} /> : null}
        {clip.transition && <Badge cls="transition" title="Transición con el clip anterior" icon={ArrowLeftRight} />}
        {clip.link && (
          <Badge cls="link" title="Vinculado: se mueve, recorta, divide y elimina junto con su par (Alt + arrastrar mueve solo este)" icon={Link} />
        )}
        {clip.group && <Badge cls="link" title="Agrupado: se selecciona, mueve, copia y elimina con su grupo (Alt: solo este clip)" icon={Group} />}
        {params.stabilize ? <Badge cls="fx" title="Estabilizado (se aplica al exportar)" icon={Focus} /> : null}
        {(typeof params.rotation === 'number' && params.rotation !== 0) || params.flip_h === true || params.flip_v === true ? (
          <Badge cls="fx" title="Girado o volteado" icon={RotateCw} />
        ) : null}
        {processed && <Badge cls="audio" title="Tiene procesamiento de audio (filtros, ruido, ecualizador o compresor)" icon={SlidersHorizontal} />}
        {params.mute_audio === true && hasAudio && <Badge cls="mute" title="Audio del clip silenciado" icon={VolumeX} />}
        {typeof params.volume_db === 'number' && params.volume_db !== 0 && ` ${params.volume_db > 0 ? '+' : ''}${params.volume_db} dB`}
      </span>
      {diamonds.map((d) => (
        <span key={d.key} className="kf-diamond" style={{ left: flicksToPx(d.t, zoom) }} title={`Keyframe de ${d.label.toLowerCase()}`} aria-hidden />
      ))}
      {!track.locked && (
        <>
          <div className="clip-handle left" onPointerDown={(e) => onTrimDown(e, clip, track, 'start')} />
          <div className="clip-handle right" onPointerDown={(e) => onTrimDown(e, clip, track, 'end')} />
        </>
      )}
    </div>
  )
})
