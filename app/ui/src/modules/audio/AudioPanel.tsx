import { useEffect, useMemo, useRef, useState } from 'react'
import { abUrl, api, post } from '../../api/client'
import type { AbPreview, AudioReport, Clip, DuckResult } from '../../api/types'
import { Chip } from '../../shared/Chip'
import { fileName } from '../../shared/media'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'
import { useDefaults } from '../../shared/useDefaults'
import { useProject } from '../../state/project'
import { usePlayerSnapshot, useEditor } from '../editor/EditorContext'
import { NumberField } from '../inspector/Fields'
import type { EqBand } from './eq'
import { Mixer } from './Mixer'
import { ParametricEq } from './ParametricEq'

const fmt = (v: number | null | undefined, digits = 1): string => (v === null || v === undefined ? '—' : v.toFixed(digits).replace('.', ','))

/** Medidores de un tramo de audio: sonoridad, pico real, recortes y ruido de fondo. */
function Meters({ report, title }: { report: AudioReport; title: string }) {
  const peakBad = (report.true_peak_dbtp ?? -99) > -1
  const clipped = report.clipping.runs > 0
  const hum = Object.entries(report.hum_db).sort((a, b) => b[1] - a[1])[0]
  const humHigh = hum && hum[1] > report.rms_db - 40 && hum[1] > -60
  return (
    <div className="meters" role="group" aria-label={title}>
      <div className="meter-big" title="Sonoridad integrada (EBU R128)">
        <strong>{fmt(report.integrated_lufs)}</strong>
        <span className="muted small">LUFS</span>
      </div>
      <dl className="info compact">
        <dt>Rango</dt>
        <dd>{fmt(report.lra)} LU</dd>
        <dt>Pico real</dt>
        <dd className={peakBad ? 'bad-text' : ''}>{fmt(report.true_peak_dbtp)} dBTP</dd>
        <dt>Pico de muestra</dt>
        <dd>{fmt(report.sample_peak_db)} dBFS</dd>
        <dt>Ruido de fondo</dt>
        <dd>{fmt(report.noise_floor_db)} dBFS</dd>
      </dl>
      <div className="row small wrap">
        {clipped ? (
          <Chip text={`Recortes: ${report.clipping.runs}`} tone="bad" />
        ) : (
          <Chip text="Sin recortes" tone="ok" />
        )}
        {peakBad && <Chip text="Pico por encima de −1 dBTP" tone="warn" />}
        {humHigh && <Chip text={`Zumbido de ${hum[0]} Hz`} tone="warn" />}
      </div>
      {clipped && (
        <p className="warn-text small">
          Hay {report.clipping.clipped_samples.toLocaleString('es-MX')} muestras recortadas (primera en {fmt(report.clipping.spans[0]?.[0], 2)} s): el
          sonido está saturado. Baja el volumen del clip o vuelve a grabarlo; el recorte no se puede deshacer.
        </p>
      )}
      <p className="muted small">Duración medida: {fmt(report.duration_s, 1)} s.</p>
    </div>
  )
}

export function AudioPanel() {
  const ed = useEditor()
  const { edit, setError, jobs } = useProject()
  const time = usePlayerSnapshot(ed.player).time
  const [project, setProject] = useState<AudioReport | null>(null)
  const [clipReport, setClipReport] = useState<AudioReport | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [ab, setAb] = useState<AbPreview | null>(null)
  const [duck, setDuck] = useState<DuckResult | null>(null)
  const habitualDuck = useDefaults()['audio.duck_db']
  const baseDuck = typeof habitualDuck === 'number' ? habitualDuck : -14
  const [duckDb, setDuckDb] = useState(-14)
  useEffect(() => setDuckDb(baseDuck), [baseDuck]) // tu bajada habitual es el punto de partida
  const [attack, setAttack] = useState(0.25)
  const [release, setRelease] = useState(0.6)
  const [dfn, setDfn] = useState<{ installed: boolean } | null>(null)
  const [dfnStrength, setDfnStrength] = useState(100)
  const dfnJob = jobs.find((j) => j.type === 'audio.denoise_model' && ['queued', 'running', 'cancelling'].includes(j.status))
  useEffect(() => {
    api<{ installed: boolean }>('/api/audio/denoise-model').then(setDfn).catch(() => setDfn(null))
  }, [dfnJob?.id])
  const [syncMedia, setSyncMedia] = useState('')
  const [muteCamera, setMuteCamera] = useState(true)
  const [syncInfo, setSyncInfo] = useState<{ offset_s: number; score: number; covered_s: number } | null>(null)
  const audioFiles = ed.media.filter((m) => m.kind === 'audio')
  const syncPick = audioFiles.some((m) => m.id === syncMedia) ? syncMedia : (audioFiles[0]?.id ?? '')
  const [beatEvery, setBeatEvery] = useState(1)
  const [beatInfo, setBeatInfo] = useState<{ bpm: number; markers: number } | null>(null)
  const [voiceFx, setVoiceFx] = useState<{ id: string; label: string }[]>([])
  useEffect(() => {
    api<{ effects: { id: string; label: string }[] }>('/api/audio/voice-fx').then((r) => setVoiceFx(r.effects)).catch(() => setVoiceFx([]))
  }, [])
  const audioA = useRef<HTMLAudioElement>(null)
  const audioB = useRef<HTMLAudioElement>(null)

  const selected = useMemo(
    () =>
      ed.tracks.flatMap((t) =>
        t.clips
          .filter((c) => ed.selection.has(c.id))
          .map((c) => ({ clip: c, track: t, media: ed.mediaById.get(c.media_id ?? '') }))
          .filter((x) => x.media && (x.media.kind === 'audio' || (x.media.kind === 'video' && x.media.probe.audio)) && (x.clip.speed?.num ?? 1) !== 0),
      ),
    [ed.tracks, ed.selection, ed.mediaById],
  )
  const clips: Clip[] = selected.map((s) => s.clip)
  const first = selected[0]
  const ids = clips.map((c) => c.id)
  const params = (first?.clip.params ?? {}) as Record<string, number | undefined>
  const num = (key: string, fallback: number) => (typeof params[key] === 'number' ? (params[key] as number) : fallback)
  const set = (patch: Record<string, number | null>) => void edit({ op: 'clip.update', clip_ids: ids, params: patch })
  const locked = selected.some((s) => s.track.locked)
  const musicClips = ed.tracks.filter((t) => t.kind === 'music').flatMap((t) => t.clips)
  const hasVoice = ed.tracks.some((t) => (t.kind === 'voice' || t.kind === 'video') && !t.muted && t.clips.length > 0)
  const eqBands = ((first?.clip.params as Record<string, unknown> | undefined)?.eq_bands ?? []) as EqBand[]
  const processing =
    ['highpass_hz', 'lowpass_hz', 'hum_hz', 'denoise_db', 'eq_low_db', 'eq_mid_db', 'eq_high_db', 'comp_ratio'].some(
      (k) => typeof params[k] === 'number' && params[k] !== 0 && !(k === 'comp_ratio' && params[k] === 1),
    ) ||
    eqBands.some((b) => b.gain !== 0) ||
    typeof (first?.clip.params as Record<string, unknown> | undefined)?.voice_fx === 'string' ||
    typeof (first?.clip.params as Record<string, unknown> | undefined)?.audio_from === 'string'

  const run = async <T,>(name: string, fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(name)
    setError(null)
    try {
      return await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      return undefined
    } finally {
      setBusy(null)
    }
  }

  const compare = () =>
    run('ab', async () => {
      if (!first) return
      const c = first.clip
      const inside = Math.min(Math.max(0, time - c.timeline_start), Math.max(0, c.duration - F))
      const speed = c.speed ? c.speed.num / c.speed.den : 1
      const r = await post<AbPreview>('/api/audio/ab', { clip_id: c.id, start_s: (inside / F) * speed, duration_s: 8 })
      setAb(r)
    })

  return (
    <section className="side-panel audio-panel">
      <div className="panel-head">
        <h2>Audio</h2>
      </div>

      <h3>Mezclador</h3>
      <Mixer />
      <p className="muted small">Volumen, panorámica, silencio y solo de cada pista, con su nivel mientras reproduces. Doble clic en un deslizador lo vuelve a 0.</p>

      <h3>Montaje</h3>
      <p className="muted small">Mide la mezcla completa con volúmenes, filtros y keyframes aplicados, igual que se exportará.</p>
      <button disabled={busy !== null} onClick={() => void run('project', async () => setProject(await api<AudioReport>('/api/audio/project/analyze')))}>
        {busy === 'project' ? 'Midiendo…' : 'Medir el montaje'}
      </button>
      {project && <Meters report={project} title="Medidores del montaje" />}
      <p className="muted small">
        Para normalizar la sonoridad, elige un objetivo al exportar (por ejemplo −14 LUFS para YouTube y redes). El resultado se mide en el archivo final.
      </p>

      <h3>Música bajo la voz</h3>
      <p className="muted small">
        Detecta dónde se habla (en este equipo) y baja la música solo en esos tramos con keyframes de volumen que puedes editar.
        {musicClips.length === 0 && ' Primero añade música en una pista de «Música».'}
        {musicClips.length > 0 && !hasVoice && ' Falta voz: pon el video o la voz en una pista de video o de voz.'}
      </p>
      <NumberField label="Bajada" unit="dB" min={-30} max={-3} step={1} value={duckDb} isDefault={duckDb === baseDuck} onCommit={setDuckDb} onReset={() => setDuckDb(baseDuck)} />
      <NumberField label="Entrada" unit="s" min={0.05} max={2} step={0.05} value={attack} isDefault={attack === 0.25} onCommit={setAttack} onReset={() => setAttack(0.25)} />
      <NumberField label="Salida" unit="s" min={0.1} max={3} step={0.1} value={release} isDefault={release === 0.6} onCommit={setRelease} onReset={() => setRelease(0.6)} />
      <button
        className="primary"
        disabled={busy !== null || musicClips.length === 0 || !hasVoice}
        onClick={() => void run('duck', async () => setDuck(await post<DuckResult>('/api/audio/duck', { duck_db: duckDb, attack_s: attack, release_s: release })))}
      >
        {busy === 'duck' ? 'Detectando voz…' : `Bajar la música bajo la voz (${musicClips.length} clip${musicClips.length === 1 ? '' : 's'})`}
      </button>
      {duck && (
        <div className="banner small" role="status">
          {duck.speech_spans} tramos con voz ({duck.speech_s} s). Keyframes creados en {duck.ducked} clip{duck.ducked === 1 ? '' : 's'} de música: edítalos en
          Propiedades → Keyframes. Ctrl+Z lo deshace todo.
        </div>
      )}

      <h3>Clip seleccionado</h3>
      {!first ? (
        <p className="muted small">Selecciona un clip con audio en la línea de tiempo para medirlo y procesarlo.</p>
      ) : (
        <>
          <p className="small">
            <strong>{first.media ? fileName(first.media.path) : 'Clip'}</strong>
            {clips.length > 1 && ` y ${clips.length - 1} más`}
            {locked && <Chip text="Pista bloqueada" tone="warn" />}
          </p>
          <button disabled={busy !== null} onClick={() => void run('clip', async () => setClipReport(await api<AudioReport>(`/api/audio/clip/${first.clip.id}/analyze`)))}>
            {busy === 'clip' ? 'Midiendo…' : 'Medir este clip (original)'}
          </button>
          {clipReport && clipReport.clip_id === first.clip.id && <Meters report={clipReport} title="Medidores del clip" />}

          {first.media?.kind === 'video' && (
            <>
              <h4>Sincronizar audio externo</h4>
              {audioFiles.length === 0 ? (
                <p className="muted small">Importa a la biblioteca el audio de la grabadora o del micrófono de solapa para alinearlo con este clip.</p>
              ) : (
                <>
                  <label className="select-field">
                    Grabación
                    <select value={syncPick} onChange={(e) => setSyncMedia(e.target.value)}>
                      {audioFiles.map((m) => (
                        <option key={m.id} value={m.id}>{fileName(m.path)}</option>
                      ))}
                    </select>
                  </label>
                  <label className="check">
                    <input type="checkbox" checked={muteCamera} onChange={(e) => setMuteCamera(e.target.checked)} />
                    Silenciar el sonido de la cámara
                  </label>
                  <button disabled={locked || busy !== null || !syncPick}
                    onClick={() => void run('sync', async () => setSyncInfo(await post('/api/audio/sync', { clip_id: first.clip.id, media_id: syncPick, mute_camera: muteCamera })))}>
                    {busy === 'sync' ? 'Buscando dónde coinciden…' : 'Sincronizar'}
                  </button>
                  {syncInfo && (
                    <p className="muted small" role="status">
                      Colocada en una pista de audio y vinculada al clip: la grabación iba {Math.abs(syncInfo.offset_s).toFixed(3).replace('.', ',')} s{' '}
                      {syncInfo.offset_s >= 0 ? 'por delante' : 'por detrás'} de la cámara; cubre {String(syncInfo.covered_s).replace('.', ',')} s. Ctrl+Z lo deshace.
                    </p>
                  )}
                  <p className="muted small">Compara el sonido de las dos grabaciones (sin modelo) y coloca la externa justo a la par, con precisión de menos de 1 ms.</p>
                </>
              )}
            </>
          )}

          <h4>Ritmo</h4>
          <div className="row small">
            <label className="field-label grow">
              Marcar
              <select value={beatEvery} onChange={(e) => setBeatEvery(Number(e.target.value))}>
                <option value={1}>Cada tiempo</option>
                <option value={2}>Cada 2 tiempos</option>
                <option value={4}>Cada 4 tiempos (compás)</option>
                <option value={8}>Cada 8 tiempos</option>
              </select>
            </label>
            <button disabled={busy !== null} onClick={() => void run('beats', async () => setBeatInfo(await post<{ bpm: number; markers: number }>('/api/audio/beats', { clip_id: first.clip.id, every: beatEvery })))}>
              {busy === 'beats' ? 'Buscando el ritmo…' : 'Marcar el ritmo'}
            </button>
          </div>
          {beatInfo && (
            <p className="muted small" role="status">
              {String(beatInfo.bpm).replace('.', ',')} BPM · {beatInfo.markers} marcadores morados «Ritmo» en la línea de tiempo. Si salen el doble de los que oyes, elige «Cada 2 tiempos».
            </p>
          )}
          <button className="link small" disabled={busy !== null} onClick={() => void run('beats-clear', async () => { await post('/api/audio/beats/clear', {}); setBeatInfo(null) })}>
            Quitar los marcadores de ritmo
          </button>

          <h4>Filtros</h4>
          <NumberField label="Cortar graves" unit="Hz" min={0} max={600} step={10} value={num('highpass_hz', 0)} isDefault={!('highpass_hz' in params)}
            disabled={locked} onCommit={(v) => set({ highpass_hz: v === 0 ? null : Math.max(20, v) })} onReset={() => set({ highpass_hz: null })} />
          <NumberField label="Cortar agudos" unit="Hz" min={0} max={22000} step={500} value={num('lowpass_hz', 0)} isDefault={!('lowpass_hz' in params)}
            disabled={locked} onCommit={(v) => set({ lowpass_hz: v === 0 ? null : Math.max(1000, v) })} onReset={() => set({ lowpass_hz: null })} />
          <p className="muted small">0 = apagado. Cortar graves en 80–120 Hz quita retumbos de la voz.</p>

          <h4>Zumbido de la red eléctrica</h4>
          <label className="select-field">
            Frecuencia
            <select value={num('hum_hz', 0)} disabled={locked} onChange={(e) => set({ hum_hz: Number(e.target.value) || null, hum_harmonics: null })}>
              <option value={0}>Apagado</option>
              <option value={60}>60 Hz (México, América)</option>
              <option value={50}>50 Hz (Europa, Asia)</option>
            </select>
          </label>
          {num('hum_hz', 0) > 0 && (
            <NumberField label="Armónicos" unit="" min={1} max={6} step={1} value={num('hum_harmonics', 3)} isDefault={!('hum_harmonics' in params)}
              disabled={locked} onCommit={(v) => set({ hum_harmonics: v })} onReset={() => set({ hum_harmonics: null })} />
          )}

          <h4>Reducción de ruido</h4>
          <NumberField label="Reducción" unit="dB" min={0} max={40} step={1} value={num('denoise_db', 0)} isDefault={!('denoise_db' in params)}
            disabled={locked || busy !== null}
            onCommit={(v) => void run('denoise', async () => void (await post('/api/audio/denoise', { clip_ids: ids, amount_db: v })))}
            onReset={() => void run('denoise', async () => void (await post('/api/audio/denoise', { clip_ids: ids, amount_db: 0 })))} />
          {typeof params.denoise_floor_db === 'number' && <p className="muted small">Ruido de fondo medido: {fmt(params.denoise_floor_db)} dBFS.</p>}

          <h4>Reducción de ruido por modelo</h4>
          <p className="muted small">
            DeepFilterNet3 limpia el audio completo del medio con un modelo local (unas 7 veces más rápido que el tiempo real). El original no se toca; se oye al exportar y en la comparación A/B.
          </p>
          {!dfn?.installed ? (
            <p className="warn-text small">Falta el modelo (25,7 MB, MIT o Apache-2.0): descárgalo en el panel de modelos.</p>
          ) : typeof (first.clip.params as Record<string, unknown> | undefined)?.audio_from === 'string' ? (
            <div className="row small wrap">
              <Chip text="Audio limpio por modelo" tone="ok" />
              <button disabled={locked || busy !== null} onClick={() => void run('dfn-clear', async () => void (await post('/api/audio/denoise-model/clear', { clip_ids: ids })))}>
                Volver al audio original
              </button>
            </div>
          ) : dfnJob ? (
            <div className="row small">
              <progress max={1} value={dfnJob.progress} />
              <span>{Math.round(dfnJob.progress * 100)} %</span>
            </div>
          ) : (
            <>
              <label className="field-label">
                Intensidad
                <select value={dfnStrength} onChange={(e) => setDfnStrength(Number(e.target.value))}>
                  <option value={12}>Suave (hasta 12 dB)</option>
                  <option value={24}>Media (hasta 24 dB)</option>
                  <option value={100}>Máxima (sin límite)</option>
                </select>
              </label>
              <button disabled={locked || busy !== null} onClick={() => void run('dfn', async () => void (await post('/api/audio/denoise-model', { clip_ids: ids, strength_db: dfnStrength })))}>
                Limpiar el audio con el modelo
              </button>
            </>
          )}

          <h4>Ecualizador</h4>
          {(
            [
              ['eq_low_db', 'Graves (120 Hz)'],
              ['eq_mid_db', 'Medios (1,5 kHz)'],
              ['eq_high_db', 'Agudos (6 kHz)'],
            ] as const
          ).map(([key, label]) => (
            <NumberField key={key} label={label} unit="dB" min={-12} max={12} step={0.5} value={num(key, 0)} isDefault={!(key in params)}
              disabled={locked} onCommit={(v) => set({ [key]: v === 0 ? null : v })} onReset={() => set({ [key]: null })} />
          ))}

          <h4>Ecualizador paramétrico</h4>
          <ParametricEq bands={eqBands} disabled={locked}
            onChange={(bands) => void edit({ op: 'clip.update', clip_ids: ids, params: { eq_bands: bands.length ? bands : null } })} />

          <h4>Compresor</h4>
          <NumberField label="Proporción" unit=": 1" min={1} max={20} step={0.5} value={num('comp_ratio', 1)} isDefault={!('comp_ratio' in params)}
            disabled={locked} onCommit={(v) => set({ comp_ratio: v <= 1 ? null : v })} onReset={() => set({ comp_ratio: null })} />
          {num('comp_ratio', 1) > 1 && (
            <>
              <NumberField label="Umbral" unit="dB" min={-60} max={0} step={1} value={num('comp_threshold_db', -18)} isDefault={!('comp_threshold_db' in params)}
                disabled={locked} onCommit={(v) => set({ comp_threshold_db: v })} onReset={() => set({ comp_threshold_db: null })} />
              <NumberField label="Ataque" unit="ms" min={1} max={500} step={1} value={num('comp_attack_ms', 20)} isDefault={!('comp_attack_ms' in params)}
                disabled={locked} onCommit={(v) => set({ comp_attack_ms: v })} onReset={() => set({ comp_attack_ms: null })} />
              <NumberField label="Liberación" unit="ms" min={10} max={2000} step={10} value={num('comp_release_ms', 250)} isDefault={!('comp_release_ms' in params)}
                disabled={locked} onCommit={(v) => set({ comp_release_ms: v })} onReset={() => set({ comp_release_ms: null })} />
              <NumberField label="Ganancia" unit="dB" min={0} max={24} step={0.5} value={num('comp_makeup_db', 0)} isDefault={!('comp_makeup_db' in params)}
                disabled={locked} onCommit={(v) => set({ comp_makeup_db: v === 0 ? null : v })} onReset={() => set({ comp_makeup_db: null })} />
            </>
          )}

          <h4>Efecto de voz</h4>
          <label className="select-field">
            Efecto
            <select value={String((first.clip.params as Record<string, unknown> | undefined)?.voice_fx ?? '')} disabled={locked}
              onChange={(e) => void edit({ op: 'clip.update', clip_ids: ids, params: { voice_fx: e.target.value || null } })}>
              <option value="">Ninguno</option>
              {voiceFx.map((v) => (
                <option key={v.id} value={v.id}>{v.label}</option>
              ))}
            </select>
          </label>
          <p className="muted small">Cambia el tono o el carácter de la voz sin alterar la duración. Se oye al exportar y en la comparación de abajo.</p>

          <h4>Escuchar antes y después</h4>
          <p className="muted small">
            La reproducción del editor aplica volumen, fundidos, keyframes, panorámica y el ecualizador paramétrico. Los demás filtros se aplican al exportar;
            para oírlos ahora, compara 8 segundos desde el cabezal.
          </p>
          <button disabled={!processing || busy !== null} onClick={() => void compare()}>
            {busy === 'ab' ? 'Preparando…' : 'Comparar (A original · B procesado)'}
          </button>
          {ab && (
            <div className="ab" role="group" aria-label="Comparación A/B">
              <div className="row small">
                <strong>A · original</strong>
                <audio ref={audioA} controls src={abUrl(ab.key, 'a')} preload="auto" onPlay={() => audioB.current?.pause()} />
              </div>
              <div className="row small">
                <strong>B · procesado</strong>
                <audio ref={audioB} controls src={abUrl(ab.key, 'b')} preload="auto" onPlay={() => audioA.current?.pause()} />
              </div>
              <p className="small">
                Ruido de fondo: {fmt(ab.stats.noise_floor_before_db)} → <strong>{fmt(ab.stats.noise_floor_after_db)} dBFS</strong> · nivel de la voz:{' '}
                {fmt(ab.stats.rms_before_db)} → {fmt(ab.stats.rms_after_db)} dBFS
              </p>
            </div>
          )}
        </>
      )}
    </section>
  )
}
