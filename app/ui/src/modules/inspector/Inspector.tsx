import { useState } from 'react'
import { ArrowDown, ArrowUp, FlipHorizontal2, FlipVertical2, Link, Snowflake } from 'lucide-react'
import type { Clip, Track } from '../../api/types'
import { fileName } from '../../shared/media'
import { FLICKS_PER_SECOND as F, formatTimecode } from '../../shared/timebase'
import { clipSpeed } from '../../render/playerMath'
import { panLabel } from '../audio/eq'

const BLEND_OPTIONS: [string, string][] = [
  ['', 'Normal'], ['multiply', 'Multiplicar'], ['screen', 'Trama'], ['overlay', 'Superponer'], ['darken', 'Oscurecer'],
  ['lighten', 'Aclarar'], ['difference', 'Diferencia'], ['add', 'Añadir'], ['hardlight', 'Luz fuerte'],
  ['dodge', 'Sobreexponer color'], ['burn', 'Subexponer color'],
]
import { useProject } from '../../state/project'
import { isSoundTrack, useEditor, usePlayerSnapshot } from '../editor/EditorContext'
import { FPS_CHOICES } from '../home/aspect'
import { KeyframesEditor } from '../keyframes/KeyframesEditor'
import { ClipToolsSection } from './ClipToolsSection'
import { FaceReframeSection } from './FaceReframeSection'
import { MulticamSection } from './MulticamSection'
import { NumberField } from './Fields'
import { RampEditor } from './RampEditor'
import { RangeEffectsSection } from './RangeEffectsSection'
import { TrackingSection } from './TrackingSection'

const RESOLUTIONS = [
  { label: '1920×1080 (Full HD, 16:9)', w: 1920, h: 1080 },
  { label: '1280×720 (HD, 16:9)', w: 1280, h: 720 },
  { label: '3840×2160 (4K, 16:9)', w: 3840, h: 2160 },
  { label: '1080×1920 (vertical, 9:16)', w: 1080, h: 1920 },
  { label: '1080×1080 (cuadrado, 1:1)', w: 1080, h: 1080 },
  { label: '1080×1350 (retrato, 4:5)', w: 1080, h: 1350 },
]
const FPS = FPS_CHOICES

/** Parte del clip que se muestra: todo, o una pestaña del inspector (Vídeo, Audio o Velocidad). */
export type ClipSection = 'all' | 'video' | 'audio' | 'speed'

export function Inspector({ section = 'all' }: { section?: ClipSection }) {
  const ed = useEditor()
  const selected = ed.tracks.flatMap((t) => t.clips.filter((c) => ed.selection.has(c.id)).map((c) => ({ clip: c, track: t })))
  if (selected.length > 0) return <ClipInspector items={selected} section={section} />
  const track = ed.tracks.find((t) => t.id === ed.selectedTrackId)
  if (track) return <TrackInspector track={track} />
  return <ProjectInspector />
}

function ClipInspector({ items, section }: { items: { clip: Clip; track: Track }[]; section: ClipSection }) {
  const { edit, scope } = useProject()
  const inCompound = scope.length > 0
  const ed = useEditor()
  const first = items[0].clip
  const ids = items.map((i) => i.clip.id)
  const locked = items.some((i) => i.track.locked)
  const isScene = items.every((i) => !!i.clip.scene)
  // En una pista de sonido, un vídeo es su audio separado: no tiene imagen.
  const visualItems = items.filter((i) => !isSoundTrack(i.track) && (i.clip.scene || i.clip.sequence || ['video', 'image'].includes(ed.mediaById.get(i.clip.media_id ?? '')?.kind ?? '')))
  const hasVisual = visualItems.length > 0
  const hasAudio = items.some((i) => {
    if (i.clip.sequence) return true
    const m = ed.mediaById.get(i.clip.media_id ?? '')
    return !!m && (m.kind === 'audio' || (m.kind === 'video' && !!m.probe.audio))
  })
  const visualFirst = visualItems[0]?.clip ?? first
  const params = first.params ?? {}
  const vparams = visualFirst.params ?? {}
  const num = (key: string, fallback: number) => (typeof params[key] === 'number' ? (params[key] as number) : fallback)
  const vnum = (key: string, fallback: number) => (typeof vparams[key] === 'number' ? (vparams[key] as number) : fallback)
  const set = (patch: Record<string, number | boolean | null>) => void edit({ op: 'clip.update', clip_ids: ids, params: patch })
  const setVisual = (patch: Record<string, number | boolean | string | object | null>) =>
    void edit({ op: 'clip.update', clip_ids: visualItems.map((i) => i.clip.id), params: patch })
  const zoomed = vnum('zoom', 1) !== 1 || !!(visualFirst.automation as Record<string, unknown> | undefined)?.zoom
  const media = ed.mediaById.get(first.media_id ?? '')
  const seconds = (key: string) => Math.round((num(key, 0) / F) * 10) / 10
  const playhead = usePlayerSnapshot(ed.player).time
  const single = items.length === 1
  const speed = clipSpeed(first)
  const frozen = speed === 0
  const isVideo = media?.kind === 'video' && !isSoundTrack(items[0].track)
  const [ripple, setRipple] = useState(false)
  // Qué partes van en esta pestaña. Sin imagen, la pestaña Audio lleva también lo común (datos, fotogramas clave, fundidos).
  const show = {
    common: section === 'all' || section === 'video' || (section === 'audio' && !hasVisual),
    audio: section === 'all' || section === 'audio',
    speed: section === 'all' || section === 'speed',
    video: section === 'all' || section === 'video',
  }

  return (
    <section className="side-panel inspector">
      <div className="panel-head">
        <h2>{items.length === 1 ? 'Clip' : `${items.length} clips`}</h2>
        {locked && <span className="chip warn">Pista bloqueada</span>}
      </div>
      {show.common && items.length === 1 && (
        <dl className="info">
          <dt>{isScene ? 'Gráfico' : first.sequence ? 'Clip compuesto' : 'Medio'}</dt>
          <dd title={media?.path}>{isScene || first.sequence ? (first.name ?? 'Escena') : media ? fileName(media.path) : '—'}</dd>
          <dt>Inicio</dt>
          <dd>{formatTimecode(first.timeline_start, ed.rate)}</dd>
          <dt>Duración</dt>
          <dd>{formatTimecode(first.duration, ed.rate)}</dd>
          <dt>Desde el origen</dt>
          <dd>{formatTimecode(first.source_in ?? 0, ed.rate)}</dd>
        </dl>
      )}
      {show.common && items.length === 1 && first.sequence && (
        <div className="compound-box">
          <p className="muted small">
            Clip compuesto: la posición, la escala, la opacidad, los fundidos y la velocidad se aplican al conjunto. El color y los efectos se
            cambian en los clips de dentro. Si lo copias, las copias comparten el contenido.
          </p>
          <label className="compound-name">
            Nombre
            <input key={first.name} defaultValue={first.name ?? ''} maxLength={120} disabled={locked} aria-label="Nombre del clip compuesto"
              onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
              onBlur={(e) => {
                const name = e.target.value.trim()
                if (name && name !== first.name) void edit({ op: 'sequence.rename', sequence_id: first.sequence, name })
                else e.target.value = first.name ?? ''
              }} />
          </label>
          <div className="row wrap">
            <button className="btn" onClick={() => ed.actions.openCompound(first.id)}>Abrir</button>
            <button className="btn" disabled={locked} onClick={() => ed.actions.uncompound(first.id)}>Deshacer el compuesto</button>
          </div>
        </div>
      )}
      {show.common && items.length === 1 && first.link && (
        <p className="muted small">
          <Link size={13} aria-hidden className="inline-icon" /> Vinculado: se mueve, recorta, divide y elimina junto con su par. Alt + arrastrar mueve solo este clip; «Desvincular» (Ctrl+Mayús+L) los separa.
        </p>
      )}
      {show.audio && hasAudio && (
        <>
          <h3>Audio</h3>
          <NumberField label="Volumen" unit="dB" min={-60} max={12} step={0.5} value={num('volume_db', 0)} isDefault={!('volume_db' in params)}
            disabled={locked} onCommit={(v) => set({ volume_db: v })} onReset={() => set({ volume_db: null })} />
          <NumberField label={`Panorámica · ${panLabel(num('pan', 0))}`} unit="%" min={-100} max={100} step={5} value={Math.round(num('pan', 0) * 100)}
            isDefault={!('pan' in params)} disabled={locked} onCommit={(v) => set({ pan: v === 0 ? null : v / 100 })} onReset={() => set({ pan: null })} />
          <label className="check">
            <input type="checkbox" checked={params.mute_audio === true} disabled={locked}
              onChange={(e) => set({ mute_audio: e.target.checked ? true : null })} />
            Silenciar el audio de este clip
          </label>
        </>
      )}
      {show.common && single && !isScene && !first.sequence && !first.ramp && media && (
        <RangeEffectsSection clip={first} visual={hasVisual} audio={hasAudio} locked={locked} />
      )}
      {show.speed && single && ((media && media.kind !== 'image') || !!first.sequence) && (
        <>
          <h3>Velocidad</h3>
          {first.ramp ? null : frozen ? (
            <p className="muted small">
              Fotograma congelado: muestra una sola imagen del video durante todo el clip y no tiene sonido. Para cambiar su duración, recorta
              el clip.
            </p>
          ) : (
            <>
              <NumberField label="Velocidad" unit="%" min={25} max={400} step={5} value={Math.round(speed * 100)}
                isDefault={speed === 1} disabled={locked}
                onCommit={(v) => void edit({ op: 'clip.speed', clip_id: first.id, speed: v / 100, ripple })}
                onReset={() => void edit({ op: 'clip.speed', clip_id: first.id, speed: 1, ripple })} />
              <label className="check small" title="Al cambiar la velocidad el clip dura más o menos: con esto, los clips siguientes de la pista se desplazan en vez de chocar">
                <input type="checkbox" checked={ripple} onChange={(e) => setRipple(e.target.checked)} />
                Mover los clips siguientes de la pista
              </label>
              <p className="muted small">El tono del audio se conserva. Con 25–400 % el sonido y la imagen siguen sincronizados.</p>
            </>
          )}
          {isVideo && !frozen && <RampEditor clip={first} locked={locked} />}
          {isVideo && !frozen && !first.ramp && (
            <button
              disabled={locked || playhead < first.timeline_start || playhead >= first.timeline_start + first.duration}
              title="Inserta un fotograma congelado de 2 s en la posición del cabezal (los clips siguientes de esta pista se desplazan)"
              onClick={() => void edit({ op: 'clip.freeze', clip_id: first.id, time: playhead, duration: 2 * F })}
              className="btn-icon"
            >
              <Snowflake size={15} aria-hidden />
              Congelar fotograma en el cabezal
            </button>
          )}
        </>
      )}
      {show.video && hasVisual && (
        <>
          <h3>Imagen</h3>
          <NumberField label="Opacidad" unit="%" min={0} max={100} step={1} value={Math.round(vnum('opacity', 1) * 100)}
            isDefault={!('opacity' in vparams)} disabled={locked}
            onCommit={(v) => setVisual({ opacity: v / 100 })} onReset={() => setVisual({ opacity: null })} />
          <label className="select-field">
            Fusión
            <select value={String(vparams.blend_mode ?? '')} disabled={locked} onChange={(e) => setVisual({ blend_mode: e.target.value || null })}
              title="Cómo se mezcla este clip con lo que hay debajo (se ve igual en la vista previa y al exportar)">
              {BLEND_OPTIONS.map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </label>
          {inCompound && !!vparams.blend_mode && (
            <p className="muted small">
              Dentro de un clip compuesto la fusión se ve en el visor, pero se exporta como «normal»: el compuesto se renderiza con
              transparencia y no hay nada debajo con lo que mezclar. Pon la fusión en el clip compuesto.
            </p>
          )}
          {!isScene && (() => {
            const matte = vparams.track_matte as { mode: 'alpha' | 'luma'; invert?: boolean } | undefined
            return (
              <>
                <label className="select-field">
                  Máscara de pista
                  <select value={matte?.mode ?? ''} disabled={locked}
                    title="Recorta este clip con lo que hay en la pista de encima en ese momento (esa pista no se dibuja)"
                    onChange={(e) => setVisual({ track_matte: e.target.value ? { mode: e.target.value, ...(matte?.invert ? { invert: true } : {}) } : null })}>
                    <option value="">Ninguna</option>
                    <option value="alpha">Alfa de la pista de encima</option>
                    <option value="luma">Luminosidad de la pista de encima</option>
                  </select>
                </label>
                {matte && (
                  <>
                    <label className="check">
                      <input type="checkbox" checked={!!matte.invert} disabled={locked}
                        onChange={(e) => setVisual({ track_matte: { mode: matte.mode, ...(e.target.checked ? { invert: true } : {}) } })} />
                      Invertir (se ve donde la máscara NO está)
                    </label>
                    <p className="muted small">Se ve al exportar y con «Renderizar» bajo el visor; mientras editas, el visor muestra las dos pistas tal cual.</p>
                  </>
                )}
              </>
            )
          })()}
          {!isScene && (
            <NumberField label="Escala" unit="%" min={10} max={300} step={1} value={Math.round(vnum('scale', 1) * 100)}
              isDefault={!('scale' in vparams)} disabled={locked}
              onCommit={(v) => setVisual({ scale: v / 100 })} onReset={() => setVisual({ scale: null })} />
          )}
          <NumberField label="Posición X" unit="%" min={-100} max={100} step={1} value={Math.round(vnum('x', 0) * 100)}
            isDefault={!('x' in vparams)} disabled={locked}
            onCommit={(v) => setVisual({ x: v / 100 })} onReset={() => setVisual({ x: null })} />
          <NumberField label="Posición Y" unit="%" min={-100} max={100} step={1} value={Math.round(vnum('y', 0) * 100)}
            isDefault={!('y' in vparams)} disabled={locked}
            onCommit={(v) => setVisual({ y: v / 100 })} onReset={() => setVisual({ y: null })} />
          <h3>Transformar</h3>
          <NumberField label="Rotación" unit="°" min={-360} max={360} step={1} value={vnum('rotation', 0)}
            isDefault={!('rotation' in vparams)} disabled={locked}
            onCommit={(v) => setVisual({ rotation: v })} onReset={() => setVisual({ rotation: null })} />
          <div className="row">
            <span className="muted small">Voltear</span>
            <button aria-pressed={vparams.flip_h === true} className={`btn-icon ${vparams.flip_h === true ? 'on' : ''}`} disabled={locked}
              aria-label="Voltear horizontal" title="Voltear horizontalmente (espejo)"
              onClick={() => setVisual({ flip_h: vparams.flip_h === true ? null : true })}>
              <FlipHorizontal2 size={15} aria-hidden />
              Horizontal
            </button>
            <button aria-pressed={vparams.flip_v === true} className={`btn-icon ${vparams.flip_v === true ? 'on' : ''}`} disabled={locked}
              aria-label="Voltear vertical" title="Voltear verticalmente" onClick={() => setVisual({ flip_v: vparams.flip_v === true ? null : true })}>
              <FlipVertical2 size={15} aria-hidden />
              Vertical
            </button>
          </div>
          {zoomed ? (
            <p className="muted small">El recorte no se combina con el zoom (los dos reencuadran la imagen): quita el zoom para recortar.</p>
          ) : (
            (['crop_left', 'crop_right', 'crop_top', 'crop_bottom'] as const).map((key) => (
              <NumberField key={key}
                label={{ crop_left: 'Recorte izquierda', crop_right: 'Recorte derecha', crop_top: 'Recorte arriba', crop_bottom: 'Recorte abajo' }[key]}
                unit="%" min={0} max={90} step={1} value={Math.round(vnum(key, 0) * 100)} isDefault={!(key in vparams)} disabled={locked}
                onCommit={(v) => setVisual({ [key]: v / 100 })} onReset={() => setVisual({ [key]: null })} />
            ))
          )}
          <NumberField label="Anclaje X" unit="%" min={0} max={100} step={1} value={Math.round(vnum('anchor_x', 0.5) * 100)}
            isDefault={!('anchor_x' in vparams)} disabled={locked}
            onCommit={(v) => setVisual({ anchor_x: v / 100 })} onReset={() => setVisual({ anchor_x: null })} />
          <NumberField label="Anclaje Y" unit="%" min={0} max={100} step={1} value={Math.round(vnum('anchor_y', 0.5) * 100)}
            isDefault={!('anchor_y' in vparams)} disabled={locked}
            onCommit={(v) => setVisual({ anchor_y: v / 100 })} onReset={() => setVisual({ anchor_y: null })} />
          <p className="muted small">
            El anclaje es el punto de la imagen alrededor del que gira y se escala (50 % = centro). El recorte oculta bordes sin mover lo que queda.
          </p>
          {!isScene && visualItems.length >= 2 && visualItems.length <= 4 && (
            <div className="split-screen-box" data-testid="split-screen-section">
              <h3>Pantalla dividida</h3>
              <p className="muted small">
                Coloca los {visualItems.length} clips seleccionados en un diseño de pantalla dividida y los agrupa en el mismo instante.
              </p>
              <div className="row wrap">
                {visualItems.length === 2 && (
                  <>
                    <button
                      disabled={locked}
                      onClick={() => void edit({ op: 'clip.split_screen', clip_ids: visualItems.map((i) => i.clip.id), layout: '2h' })}
                    >
                      Lado a lado (2)
                    </button>
                    <button
                      disabled={locked}
                      onClick={() => void edit({ op: 'clip.split_screen', clip_ids: visualItems.map((i) => i.clip.id), layout: '2v' })}
                    >
                      Arriba y abajo (2)
                    </button>
                  </>
                )}
                {visualItems.length === 3 && (
                  <button
                    disabled={locked}
                    onClick={() => void edit({ op: 'clip.split_screen', clip_ids: visualItems.map((i) => i.clip.id), layout: '3L' })}
                  >
                    3 paneles (1 izq. + 2 der.)
                  </button>
                )}
                {visualItems.length === 4 && (
                  <button
                    disabled={locked}
                    onClick={() => void edit({ op: 'clip.split_screen', clip_ids: visualItems.map((i) => i.clip.id), layout: '4grid' })}
                  >
                    Cuadrícula 2×2 (4)
                  </button>
                )}
                <button
                  disabled={locked}
                  onClick={() => void edit({ op: 'clip.split_screen', clip_ids: visualItems.map((i) => i.clip.id), layout: 'reset' })}
                >
                  Restablecer encuadre
                </button>
              </div>
            </div>
          )}
        </>
      )}
      {/* Herramientas del clip después de lo básico (imagen y transformar), como es habitual en los inspectores de clip. */}
      {show.video && single && isVideo && !frozen && media && <TrackingSection clip={first} media={media} locked={locked} />}
      {show.video && single && isVideo && !frozen && media && <FaceReframeSection clip={first} locked={locked} />}
      {show.video && single && isVideo && !frozen && media && <ClipToolsSection clip={first} media={media} locked={locked} />}
      {show.video && single && isVideo && !frozen && media && <MulticamSection clip={first} locked={locked} />}
      {show.common && single && !frozen && (hasAudio || hasVisual) && (
        <KeyframesEditor clip={first} hasAudio={hasAudio} hasVisual={hasVisual} sceneOnly={isScene} locked={locked} />
      )}
      {show.common && (
        <>
          <h3>Fundidos</h3>
          <NumberField label="Entrada" unit="s" min={0} max={10} step={0.1} value={seconds('fade_in')} isDefault={!('fade_in' in params)}
            disabled={locked} onCommit={(v) => set({ fade_in: Math.round(v * F) })} onReset={() => set({ fade_in: null })} />
          <NumberField label="Salida" unit="s" min={0} max={10} step={0.1} value={seconds('fade_out')} isDefault={!('fade_out' in params)}
            disabled={locked} onCommit={(v) => set({ fade_out: Math.round(v * F) })} onReset={() => set({ fade_out: null })} />
        </>
      )}
      <p className="muted small">
        Los cambios se aplican a {items.length === 1 ? 'este clip' : 'todos los clips seleccionados'} y se pueden deshacer.
      </p>
    </section>
  )
}

function TrackInspector({ track }: { track: Track }) {
  const { edit } = useProject()
  const ed = useEditor()
  const index = ed.tracks.findIndex((t) => t.id === track.id)
  return (
    <section className="side-panel inspector">
      <div className="panel-head">
        <h2>Pista · {track.name}</h2>
      </div>
      <NumberField label="Volumen de pista" unit="dB" min={-60} max={12} step={0.5} value={track.volume_db ?? 0}
        isDefault={(track.volume_db ?? 0) === 0}
        onCommit={(v) => void edit({ op: 'track.update', track_id: track.id, volume_db: v })}
        onReset={() => void edit({ op: 'track.update', track_id: track.id, volume_db: 0 })} />
      <div className="row">
        <button className="btn-icon" disabled={index <= 0} onClick={() => void edit({ op: 'track.move', track_id: track.id, index: index - 1 })}>
          <ArrowUp size={15} aria-hidden />
          Subir pista
        </button>
        <button className="btn-icon" disabled={index >= ed.tracks.length - 1}
          onClick={() => void edit({ op: 'track.move', track_id: track.id, index: index + 1 })}>
          <ArrowDown size={15} aria-hidden />
          Bajar pista
        </button>
      </div>
      <p className="muted small">En vídeo, las pistas de arriba se componen encima de las de abajo.</p>
      <button className="danger" disabled={track.locked}
        onClick={() => {
          void edit({ op: 'track.remove', track_id: track.id })
          ed.setSelectedTrackId(null)
        }}>
        Eliminar pista{track.clips.length ? ` y sus ${track.clips.length} clips` : ''}
      </button>
    </section>
  )
}

function ProjectInspector() {
  const { edit, project } = useProject()
  const ed = useEditor()
  const s = project!.document.settings
  const hasClips = ed.tracks.some((t) => t.clips.length > 0)
  const resKey = `${s.width}x${s.height}`
  const known = RESOLUTIONS.some((r) => `${r.w}x${r.h}` === resKey)
  const fpsKey = `${s.fps.num}/${s.fps.den}`
  const fpsKnown = FPS.some((f) => `${f.num}/${f.den}` === fpsKey)

  return (
    <section className="side-panel inspector">
      <div className="panel-head">
        <h2>Proyecto</h2>
      </div>
      <label className="select-field">
        Resolución del lienzo
        <select
          value={resKey}
          onChange={(e) => {
            const [w, h] = e.target.value.split('x').map(Number)
            void edit({ op: 'settings.update', width: w, height: h })
          }}
        >
          {!known && <option value={resKey}>{s.width}×{s.height}</option>}
          {RESOLUTIONS.map((r) => (
            <option key={r.label} value={`${r.w}x${r.h}`}>
              {r.label}
            </option>
          ))}
        </select>
      </label>
      <label className="select-field">
        Fotogramas por segundo
        <select
          value={fpsKey}
          disabled={hasClips}
          onChange={(e) => {
            const [num, den] = e.target.value.split('/').map(Number)
            void edit({ op: 'settings.update', fps: { num, den } })
          }}
        >
          {!fpsKnown && <option value={fpsKey}>{(s.fps.num / s.fps.den).toFixed(2)}</option>}
          {FPS.map((f) => (
            <option key={f.label} value={`${f.num}/${f.den}`}>
              {f.label} fps
            </option>
          ))}
        </select>
      </label>
      <p className="muted small">
        {hasClips
          ? 'Los fotogramas por segundo no se pueden cambiar con clips en la línea de tiempo.'
          : s.format_locked
            ? 'El formato se eligió al crear el proyecto: el primer vídeo no lo cambia.'
            : 'Al añadir el primer vídeo, el proyecto adopta su resolución y sus fotogramas por segundo.'}
      </p>
      <p className="muted small">Selecciona un clip o una pista para ver sus propiedades.</p>
    </section>
  )
}
