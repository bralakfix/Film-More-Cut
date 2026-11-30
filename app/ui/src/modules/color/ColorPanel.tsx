import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, bridge, del, post } from '../../api/client'
import type { ColorParams, ColorPreset, ColorProfileInfo, WhiteBalanceResult } from '../../api/types'
import { Chip } from '../../shared/Chip'
import { fileName } from '../../shared/media'
import { useProject } from '../../state/project'
import { usePlayerSnapshot, useEditor, type PreviewClick } from '../editor/EditorContext'
import { COLOR_CONTROLS, type ColorKey, cleanColor, colorIsEmpty, pointInSource } from '../keyframes/helpers'
import { ColorWheel } from './ColorWheel'
import { CurveEditor } from './CurveEditor'
import { matchCandidates } from './match'
import { ScopesSection } from './ScopesSection'
import { HSL_BANDS, HSL_SLIDERS, type Triple, WHEELS } from './wheels'

type Point = [number, number]

/** Lo que calculó el color automático para un clip (y la parte de píxeles casi grises que encontró). */
interface AutoColorResult {
  temperature: number
  tint: number
  exposure: number
  contrast: number
  neutral: number
}

/** Deslizador que muestra el cambio al instante en la vista previa y lo confirma (una operación deshacible) al soltar. */
function Slider({
  label, value, min, max, step, hint, disabled, onDraft, onCommit, onReset,
}: {
  label: string
  value: number
  min: number
  max: number
  step: number
  hint?: string
  disabled?: boolean
  onDraft: (v: number) => void
  onCommit: (v: number) => void
  onReset: () => void
}) {
  return (
    <div className="color-slider">
      <label>
        <span className="field-label">
          {label}
          {hint && <span className="muted small"> · {hint}</span>}
        </span>
        <input
          type="range"
          min={min}
          max={max}
          step={step}
          value={value}
          disabled={disabled}
          aria-label={label}
          onChange={(e) => onDraft(Number(e.target.value))}
          onPointerUp={(e) => onCommit(Number((e.target as HTMLInputElement).value))}
          onKeyUp={(e) => onCommit(Number((e.target as HTMLInputElement).value))}
          onDoubleClick={onReset}
        />
      </label>
      <span className="field-num small">{Number.isInteger(step) ? Math.round(value) : value.toFixed(2).replace('.', ',')}</span>
      {value !== 0 ? (
        <button className="link" onClick={onReset} title="Restablecer" aria-label={`Restablecer ${label}`}>
          ↺
        </button>
      ) : (
        <span />
      )}
    </div>
  )
}

export function ColorPanel() {
  const ed = useEditor()
  const { edit, setError, refresh } = useProject()
  const time = usePlayerSnapshot(ed.player).time
  const targets = useMemo(
    () =>
      ed.tracks.flatMap((t) =>
        t.clips
          .filter((c) => ed.selection.has(c.id))
          .map((c) => ({ clip: c, track: t, media: ed.mediaById.get(c.media_id ?? '') }))
          .filter((x) => x.media && x.media.kind !== 'audio'),
      ),
    [ed.tracks, ed.selection, ed.mediaById],
  )
  const first = targets[0]
  const ids = useMemo(() => targets.map((t) => t.clip.id), [targets])
  const idsKey = ids.join(',')
  const saved = ((first?.clip.params as Record<string, unknown> | undefined)?.color ?? {}) as ColorParams
  const savedKey = JSON.stringify(saved)
  const [draft, setDraft] = useState<ColorParams>(saved)
  const locked = targets.some((t) => t.track.locked)

  const [presets, setPresets] = useState<{ presets: ColorPreset[]; suggested: string[] } | null>(null)
  const [profile, setProfile] = useState<ColorProfileInfo | null>(null)
  const [wb, setWb] = useState<WhiteBalanceResult | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [presetName, setPresetName] = useState('')
  const [lutPath, setLutPath] = useState('')
  const [autoStrength, setAutoStrength] = useState(80)
  const [autoInfo, setAutoInfo] = useState<AutoColorResult | null>(null)
  const [exportedLut, setExportedLut] = useState<string | null>(null)
  const [band, setBand] = useState('red')
  const candidates = useMemo(() => matchCandidates(ed.tracks, ed.selection, ed.mediaById), [ed.tracks, ed.selection, ed.mediaById])
  const [matchRef, setMatchRef] = useState('')
  const [matchStrength, setMatchStrength] = useState(100)
  const [matchLimited, setMatchLimited] = useState(false)
  const reference = candidates.some((c) => c.id === matchRef) ? matchRef : (candidates[0]?.id ?? '')

  // Se sincroniza con lo guardado cuando cambia la selección o el proyecto.
  useEffect(() => {
    setDraft(saved)
    setLutPath(typeof saved.lut === 'string' ? saved.lut : '')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idsKey, savedKey])
  useEffect(() => setMatchLimited(false), [idsKey]) // el aviso es del último «Igualar», no de otra selección
  const mediaId = first?.media?.id
  useEffect(() => {
    api<{ presets: ColorPreset[]; suggested: string[] }>(`/api/color/presets${mediaId ? `?media_id=${mediaId}` : ''}`)
      .then(setPresets)
      .catch(() => setPresets(null))
  }, [mediaId])
  useEffect(() => {
    setProfile(null)
    if (mediaId) api<ColorProfileInfo>(`/api/color/media/${mediaId}/profile`).then(setProfile).catch(() => setProfile(null))
  }, [mediaId])
  useEffect(
    () => () => {
      ed.setColorDraft(null)
      ed.setColorBypass(false)
      ed.setEyedropper(null)
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  )

  // La vista previa muestra el borrador (a ~15 Hz como máximo) hasta que se confirma.
  const pending = useRef<number | null>(null)
  const show = useCallback(
    (color: ColorParams) => {
      setDraft(color)
      if (pending.current !== null) return
      pending.current = window.setTimeout(() => {
        pending.current = null
        ed.setColorDraft({ clipIds: ids, color: cleanColor(color) })
      }, 60)
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [ids],
  )
  const commit = useCallback(
    async (color: ColorParams) => {
      const clean = cleanColor(color)
      if (JSON.stringify(clean) === JSON.stringify(cleanColor(saved))) {
        ed.setColorDraft(null)
        return
      }
      ed.setColorDraft({ clipIds: ids, color: clean })
      const res = await edit({ op: 'clip.update', clip_ids: ids, params: { color: colorIsEmpty(clean) ? null : clean } })
      if (res) ed.setColorDraft(null)
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [ids, savedKey, edit],
  )

  const run = async (name: string, fn: () => Promise<void>) => {
    setBusy(name)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  const applyWb = (r: WhiteBalanceResult) => {
    setWb(r)
    const next = { ...draft, temperature: r.temperature, tint: r.tint }
    setDraft(next)
    void commit(next)
  }

  const eyedrop = (click: PreviewClick) => {
    ed.setEyedropper(null)
    if (!first?.media) return
    const v = first.media.probe.video
    const rotated = v?.rotation === 90 || v?.rotation === 270
    const w = (rotated ? v?.height : v?.width) ?? 16
    const h = (rotated ? v?.width : v?.height) ?? 9
    const point = pointInSource(click.box, w / h, click.px, click.py)
    if (!point) {
      setError('Ese punto cae en las barras negras: haz clic sobre la imagen.')
      return
    }
    void run('wb', async () => applyWb(await post<WhiteBalanceResult>('/api/color/white-balance', { clip_id: first.clip.id, time, point, radius: 0.02 })))
  }

  const setLut = (path: string) =>
    run('lut', async () => {
      if (!path.trim()) {
        const { lut: _l, lut_strength: _s, ...rest } = draft
        setDraft(rest)
        await commit(rest)
        return
      }
      const b = bridge()
      const res = await fetch(`${b.apiBase}/api/color/lut`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(b.token ? { 'X-Vedit-Token': b.token } : {}) },
        body: JSON.stringify({ color: { lut: path.trim() } }),
      })
      if (!res.ok) {
        const err = (await res.json().catch(() => ({}))) as { user_message?: string }
        throw new Error(err.user_message ?? 'No se pudo cargar esa LUT.')
      }
      const next = { ...draft, lut: path.trim() }
      setDraft(next)
      await commit(next)
    })

  if (!first) {
    return (
      <section className="side-panel color-panel">
        <div className="panel-head">
          <h2>Color</h2>
        </div>
        <p className="muted small">Selecciona un clip de video o una imagen en la línea de tiempo para corregir su color.</p>
      </section>
    )
  }

  const curve = draft.curve as Point[] | undefined
  const value = (k: ColorKey) => (typeof draft[k] === 'number' ? (draft[k] as number) : 0)
  const empty = colorIsEmpty(draft)

  return (
    <section className="side-panel color-panel">
      <div className="panel-head">
        <h2>Color</h2>
        <button
          className={ed.colorBypass ? 'on' : ''}
          aria-pressed={ed.colorBypass}
          title="Muestra la imagen sin corrección para comparar con el resultado"
          onClick={() => ed.setColorBypass(!ed.colorBypass)}
        >
          Antes / después
        </button>
      </div>
      <p className="small">
        <strong>{first.media ? fileName(first.media.path) : 'Clip'}</strong>
        {targets.length > 1 && ` y ${targets.length - 1} más (los ajustes se aplican a todos)`}
        {locked && <Chip text="Pista bloqueada" tone="warn" />}
      </p>
      {profile && profile.kind !== 'sdr' && (
        <div className={`banner small ${profile.kind === 'log_suspected' ? '' : 'info'}`} role="status">
          <strong>{profile.label}.</strong> {profile.message}
        </div>
      )}

      <div className="row small">
        <label className="select-field grow">
          Ajuste preestablecido
          <select
            value=""
            disabled={locked || !presets}
            onChange={(e) => {
              const p = presets?.presets.find((x) => x.id === e.target.value)
              if (p) {
                setDraft(p.color)
                void commit(p.color)
              }
            }}
          >
            <option value="">Elegir…</option>
            {presets?.suggested.length ? (
              <optgroup label="Sugeridos para esta cámara">
                {presets.presets.filter((p) => presets.suggested.includes(p.id)).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </optgroup>
            ) : null}
            <optgroup label="Incluidos">
              {presets?.presets.filter((p) => p.builtin).map((p) => (
                <option key={p.id} value={p.id} title={p.description}>
                  {p.name}
                </option>
              ))}
            </optgroup>
            {presets?.presets.some((p) => !p.builtin) && (
              <optgroup label="Míos">
                {presets.presets.filter((p) => !p.builtin).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
        </label>
        <button disabled={locked || empty} onClick={() => { setDraft({}); void commit({}) }} title="Quita toda la corrección de color del clip">
          Restablecer todo
        </button>
      </div>

      <details className="color-scopes">
        <summary>Monitores (histograma, forma de onda, vectorscopio)</summary>
        <ScopesSection time={time} version={savedKey} />
      </details>

      <h4>Color automático</h4>
      <div className="row small">
        <label className="field-label grow">
          Intensidad: {autoStrength} %
          <input type="range" min={10} max={100} step={5} value={autoStrength} onChange={(e) => setAutoStrength(Number(e.target.value))} />
        </label>
        <button
          disabled={locked || busy !== null}
          title="Analiza varios fotogramas de cada clip y ajusta temperatura, matiz, exposición y contraste (sin modelo; se puede deshacer)"
          onClick={() =>
            void run('auto', async () => {
              const r = await post<{ clips: Record<string, AutoColorResult> }>('/api/color/auto', { clip_ids: ids, strength: autoStrength / 100 })
              setAutoInfo(r.clips[first.clip.id] ?? null)
              await refresh()
            })
          }
        >
          {busy === 'auto' ? 'Analizando…' : ids.length > 1 ? `Aplicar a ${ids.length} clips` : 'Aplicar'}
        </button>
      </div>
      {autoInfo && (
        <p className="muted small">
          Temperatura {autoInfo.temperature}, matiz {autoInfo.tint}, exposición {autoInfo.exposure}, contraste {autoInfo.contrast}.
          {autoInfo.neutral < 0.02 && ' No hay zonas grises o blancas: el balance de blancos no se tocó.'}
        </p>
      )}

      <h4>Igualar con otro clip</h4>
      {candidates.length ? (
        <>
          <div className="row small">
            <label className="field-label grow">
              Referencia
              <select value={reference} onChange={(e) => setMatchRef(e.target.value)}>
                {candidates.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="row small">
            <label className="field-label grow">
              Intensidad: {matchStrength} %
              <input type="range" min={10} max={100} step={5} value={matchStrength} onChange={(e) => setMatchStrength(Number(e.target.value))} />
            </label>
            <button
              disabled={locked || busy !== null || !reference}
              title="Lleva el brillo, el contraste y el tono de cada canal al del clip de referencia, con las ruedas de sombras y luces (sin modelo; se puede deshacer)"
              onClick={() =>
                void run('match', async () => {
                  const r = await post<{ limited: string[] }>('/api/color/match', { clip_ids: ids, reference_id: reference, strength: matchStrength / 100 })
                  setMatchLimited(r.limited.length > 0)
                  await refresh()
                })
              }
            >
              {busy === 'match' ? 'Igualando…' : ids.length > 1 ? `Igualar ${ids.length} clips` : 'Igualar'}
            </button>
          </div>
          <p className="muted small">Cambia las ruedas de sombras y luces (la de medios vuelve a 0); el resto del color se conserva.</p>
          {matchLimited && (
            <p className="warn-text small">
              Las imágenes son muy distintas y las ruedas se quedaron en su tope: el resultado puede no parecerse. Prueba con una referencia de
              una escena parecida o baja la intensidad (o deshaz con Ctrl+Z).
            </p>
          )}
        </>
      ) : (
        <p className="muted small">Añade a la línea de tiempo otro clip con imagen para usarlo de referencia.</p>
      )}

      <h4>Balance de blancos</h4>
      <div className="row small">
        <button
          className={ed.eyedropper ? 'on' : ''}
          disabled={locked || busy !== null}
          onClick={() => ed.setEyedropper(ed.eyedropper ? null : eyedrop)}
          title="Después haz clic en la vista previa sobre algo que deba ser gris o blanco"
        >
          💧 Cuentagotas
        </button>
        <button
          disabled={locked || busy !== null}
          onClick={() => void run('wb', async () => applyWb(await post<WhiteBalanceResult>('/api/color/white-balance', { clip_id: first.clip.id, time })))}
          title="Analiza el fotograma actual y neutraliza la dominante de color"
        >
          {busy === 'wb' ? 'Analizando…' : 'Automático'}
        </button>
      </div>
      {ed.eyedropper && <p className="small">Haz clic en la vista previa sobre una zona gris o blanca.</p>}
      {wb && (
        <p className="muted small">
          {wb.method === 'cuentagotas' ? 'Cuentagotas' : 'Automático'}: temperatura {wb.temperature}, matiz {wb.tint}
          {wb.clamped && ' (no alcanza para neutralizar del todo esa dominante)'}.
        </p>
      )}

      <h4>Ajustes</h4>
      {COLOR_CONTROLS.map((c) => (
        <Slider
          key={c.key}
          label={c.label}
          hint={c.hint}
          value={value(c.key)}
          min={c.min}
          max={c.max}
          step={c.step}
          disabled={locked}
          onDraft={(v) => show({ ...draft, [c.key]: v })}
          onCommit={(v) => void commit({ ...draft, [c.key]: v })}
          onReset={() => {
            const next = { ...draft, [c.key]: 0 }
            show(next)
            void commit(next)
          }}
        />
      ))}

      <h4>Ruedas de color</h4>
      <div className="color-wheels">
        {WHEELS.map((w) => {
          const withWheel = (t: Triple) => ({ ...draft, wheels: { ...(draft.wheels ?? {}), [w.key]: t } })
          return (
            <ColorWheel
              key={w.key}
              label={w.label}
              hint={w.hint}
              value={(draft.wheels?.[w.key] as Triple | undefined) ?? [0, 0, 0]}
              disabled={locked}
              onDraft={(t) => show(withWheel(t))}
              onCommit={(t) => {
                const next = withWheel(t)
                setDraft(next)
                void commit(next)
              }}
            />
          )
        })}
      </div>

      <h4>HSL por color</h4>
      <div className="hsl-bands" role="tablist" aria-label="Franja de color">
        {HSL_BANDS.map((b) => {
          const touched = (draft.hsl?.[b.key] ?? [0, 0, 0]).some((v) => v !== 0)
          return (
            <button key={b.key} role="tab" aria-selected={band === b.key} className={`hsl-band${band === b.key ? ' on' : ''}`}
              title={b.label} aria-label={b.label} onClick={() => setBand(b.key)}>
              <span className="hsl-swatch" style={{ background: `hsl(${b.hue}deg 80% 50%)` }} />
              {touched && <span className="hsl-dot" aria-hidden />}
            </button>
          )
        })}
      </div>
      {HSL_SLIDERS.map((sl) => {
        const current = (draft.hsl?.[band] as Triple | undefined) ?? [0, 0, 0]
        const withValue = (v: number) => {
          const t = [...current] as Triple
          t[sl.index] = v
          return { ...draft, hsl: { ...(draft.hsl ?? {}), [band]: t } }
        }
        return (
          <Slider
            key={sl.label}
            label={`${sl.label} · ${HSL_BANDS.find((b) => b.key === band)?.label.toLowerCase()}`}
            value={current[sl.index]}
            min={sl.min}
            max={sl.max}
            step={1}
            disabled={locked}
            onDraft={(v) => show(withValue(v))}
            onCommit={(v) => void commit(withValue(v))}
            onReset={() => {
              const next = withValue(0)
              show(next)
              void commit(next)
            }}
          />
        )
      })}
      <p className="muted small">Cada franja cambia solo los colores de ese tono (los grises no). Se ve igual en la vista previa y al exportar.</p>

      <h4>Curva</h4>
      <CurveEditor
        curve={curve}
        disabled={locked}
        onChange={(c) => show({ ...draft, curve: c })}
        onCommit={(c) => {
          const next = { ...draft, curve: c }
          setDraft(next)
          void commit(next)
        }}
      />
      <p className="muted small">Arrastra los puntos · doble clic en la curva añade un punto · doble clic en un punto lo quita.</p>
      {curve && (
        <button className="link small" disabled={locked} onClick={() => { const { curve: _c, ...rest } = draft; setDraft(rest); void commit(rest) }}>
          Quitar la curva
        </button>
      )}

      <h4>LUT de color (.cube)</h4>
      <p className="muted small">
        Para material Log o HLG, usa la LUT de conversión que publica el fabricante de tu cámara. Escribe la ruta del archivo .cube.
      </p>
      <div className="row small">
        <input
          type="text"
          value={lutPath}
          placeholder="D:\luts\mi-camara.cube"
          disabled={locked}
          onChange={(e) => setLutPath(e.target.value)}
          onKeyDown={(e) => {
            e.stopPropagation()
            if (e.key === 'Enter') void setLut(lutPath)
          }}
          aria-label="Ruta de la LUT"
        />
        <button disabled={locked || busy !== null} onClick={() => void setLut(lutPath)}>
          {typeof draft.lut === 'string' && lutPath === draft.lut ? 'Cargada' : 'Aplicar'}
        </button>
      </div>
      {typeof draft.lut === 'string' && draft.lut && (
        <Slider
          label="Intensidad de la LUT"
          value={typeof draft.lut_strength === 'number' ? draft.lut_strength : 1}
          min={0}
          max={1}
          step={0.05}
          disabled={locked}
          onDraft={(v) => show({ ...draft, lut_strength: v })}
          onCommit={(v) => void commit({ ...draft, lut_strength: v })}
          onReset={() => void commit({ ...draft, lut_strength: 1 })}
        />
      )}

      <h4>Guardar como preset</h4>
      <div className="row small">
        <input type="text" value={presetName} placeholder="Nombre del preset" onChange={(e) => setPresetName(e.target.value)} onKeyDown={(e) => e.stopPropagation()} aria-label="Nombre del preset" />
        <button
          disabled={empty || !presetName.trim() || busy !== null}
          onClick={() =>
            void run('preset', async () => {
              await post('/api/color/presets', { name: presetName.trim(), color: cleanColor(draft) })
              setPresetName('')
              setPresets(await api(`/api/color/presets${mediaId ? `?media_id=${mediaId}` : ''}`))
            })
          }
        >
          Guardar
        </button>
      </div>
      <div className="row small">
        <button
          disabled={empty || busy !== null || !first}
          title="Guarda la corrección de este clip como LUT 3D (.cube, 33³) en la carpeta de exportación, para otros programas o proyectos"
          onClick={() =>
            void run('lut', async () => {
              const r = await post<{ path: string }>('/api/color/export-lut', { clip_id: first.clip.id, name: presetName.trim() || undefined })
              setExportedLut(r.path)
            })
          }
        >
          Guardar como LUT (.cube)
        </button>
      </div>
      {exportedLut && (
        <p className="muted small">
          LUT guardada: <code>{exportedLut}</code>{' '}
          {bridge().revealPath && (
            <button className="link" onClick={() => void bridge().revealPath!(exportedLut)}>
              Mostrar en la carpeta
            </button>
          )}
        </p>
      )}
      {presets?.presets.filter((p) => !p.builtin).map((p) => (
        <p key={p.id} className="row small">
          <span>{p.name}</span>
          <span className="spacer" />
          <button className="link" onClick={() => void run('preset', async () => setPresets(await del(`/api/color/presets/${p.id}`)))}>
            Borrar
          </button>
        </p>
      ))}
      <p className="muted small">
        El color se aplica con una tabla 3D: la vista previa y la exportación usan la misma, así que se ven igual (salvo redondeos de 8 bits).
      </p>
    </section>
  )
}
