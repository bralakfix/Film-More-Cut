import { useCallback, useEffect, useState } from 'react'
import { TriangleAlert } from 'lucide-react'
import { api, del, patch, post } from '../../api/client'
import type { EditingProfile, ProfileList } from '../../api/phase7'
import { useProject } from '../../state/project'

type Section = 'analysis' | 'audio' | 'captions' | 'graphics' | 'feedback'
const PRESETS: [string, string][] = [['conservative', 'Conservador'], ['balanced', 'Equilibrado'], ['tight', 'Ajustado']]

interface FieldDef {
  section: Section
  key: string
  label: string
  type: 'number' | 'select' | 'color' | 'text'
  step?: number
  options?: [string, string][]
  hint?: string
}

const FIELDS: FieldDef[] = [
  { section: 'analysis', key: 'preset', label: 'Nivel de la edición con IA', type: 'select', options: PRESETS },
  { section: 'analysis', key: 'min_pause_s', label: 'Pausa mínima a acortar (s)', type: 'number', step: 0.1 },
  { section: 'analysis', key: 'keep_pause_s', label: 'Pausa que se conserva (s)', type: 'number', step: 0.05 },
  { section: 'audio', key: 'loudness_lufs', label: 'Sonoridad objetivo (LUFS)', type: 'number', step: 1 },
  { section: 'audio', key: 'duck_db', label: 'Bajada de la música bajo la voz (dB)', type: 'number', step: 1 },
  { section: 'audio', key: 'denoise_db', label: 'Reducción de ruido (dB)', type: 'number', step: 1 },
  { section: 'captions', key: 'preset', label: 'Estilo de subtítulos', type: 'select' },
  { section: 'graphics', key: 'accent', label: 'Color de acento', type: 'color' },
  { section: 'graphics', key: 'text_color', label: 'Color del texto', type: 'color' },
  { section: 'graphics', key: 'panel', label: 'Color de fondo', type: 'color' },
  { section: 'graphics', key: 'font', label: 'Fuente de los gráficos', type: 'text' },
  { section: 'feedback', key: 'confirm_destructive_over_s', label: 'Pedir confirmación si un cambio quita más de (s)', type: 'number', step: 0.5 },
]

/** Perfiles de edición: el «estilo de la casa» por tipo de video. Al aplicarlo se guarda una copia en el proyecto. */
export function ProfilePanel() {
  const { project, edit, setError } = useProject()
  const [data, setData] = useState<ProfileList | null>(null)
  const [pick, setPick] = useState('')
  const [saveName, setSaveName] = useState('')
  const [notes, setNotes] = useState<string[]>([])
  const [channel, setChannel] = useState('')
  const version = project?.version
  const settings = project?.document.settings as { channel?: string | null } | undefined

  const reload = useCallback(() => api<ProfileList>('/api/profiles').then(setData).catch((e) => setError(String(e))), [setError])
  useEffect(() => {
    void reload()
  }, [reload, version])
  useEffect(() => setChannel(settings?.channel ?? ''), [settings?.channel])

  const guard = async (fn: () => Promise<unknown>) => {
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
    void reload()
  }

  const applied = data?.applied ?? null
  const chosen: EditingProfile | undefined = data?.profiles.find((p) => p.id === (pick || applied?.source_id))
  const current = applied?.profile

  const apply = () =>
    guard(async () => {
      const r = await post<{ notes: string[]; problems: string[] }>('/api/project/profile', { profile_id: chosen!.id })
      setNotes([...r.notes, ...r.problems])
    })
  const change = (f: FieldDef, raw: string) => {
    const value = f.type === 'number' ? (raw === '' ? null : Number(raw)) : raw === '' ? null : raw
    void guard(() => patch('/api/project/profile', { section: f.section, values: { [f.key]: value } }))
  }
  const saveChannel = () => void edit({ op: 'settings.update', channel: channel.trim() || null })

  if (!project) return null
  return (
    <section className="side-panel profiles">
      <div className="panel-head">
        <h2>Perfil de edición</h2>
      </div>
      <p className="muted small">
        Un perfil reúne los ajustes habituales de un tipo de video (ritmo, audio, subtítulos, colores de los gráficos, tono). Al aplicarlo se guarda una
        <strong> copia en este proyecto</strong>: si luego cambias el perfil, este proyecto no se mueve.
      </p>

      <label className="field-label">
        Canal o tipo de video
        <div className="row">
          <input
            type="text"
            value={channel}
            maxLength={60}
            placeholder="p. ej. mi-canal-de-cocina"
            onChange={(e) => setChannel(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') saveChannel()
              e.stopPropagation()
            }}
            onBlur={() => (settings?.channel ?? '') !== channel.trim() && saveChannel()}
          />
        </div>
      </label>
      <p className="muted small">Las reglas de la pestaña Memoria con este canal se aplican a este proyecto.</p>

      <h3>Aplicar un perfil</h3>
      <select value={chosen?.id ?? ''} onChange={(e) => setPick(e.target.value)} aria-label="Perfil">
        <option value="" disabled>
          Elige un perfil…
        </option>
        {data?.profiles.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
            {p.builtin ? '' : ' (mío)'}
          </option>
        ))}
      </select>
      {chosen && (
        <div className="profile-card">
          <p className="small">{chosen.description}</p>
          {chosen.tone && <p className="muted small">Tono: {chosen.tone}</p>}
          <p className="muted small">
            {chosen.canvas ? `${chosen.canvas.width}×${chosen.canvas.height} · ` : ''}
            {chosen.analysis?.preset ? `IA ${chosen.analysis.preset} · ` : ''}
            {chosen.audio?.loudness_lufs !== undefined ? `${chosen.audio.loudness_lufs} LUFS · ` : ''}
            {chosen.captions?.preset ? `subtítulos «${chosen.captions.preset}»` : ''}
          </p>
          {chosen.problems && chosen.problems.length > 0 && (
            <div className="banner small">
              {chosen.problems.map((p) => (
                <div key={p}>
                  <TriangleAlert size={13} aria-hidden className="inline-icon" /> {p}
                </div>
              ))}
            </div>
          )}
          <div className="row wrap">
            <button className="primary" onClick={() => void apply()} disabled={applied?.source_id === chosen.id && !applied.edited}>
              {applied?.source_id === chosen.id ? 'Ya aplicado' : 'Aplicar al proyecto'}
            </button>
            {!chosen.builtin && (
              <button onClick={() => void guard(() => del(`/api/profiles/${chosen.id}`))}>Borrar mi perfil</button>
            )}
          </div>
        </div>
      )}
      {notes.length > 0 && (
        <ul className="summary small">
          {notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}

      {applied && current && (
        <>
          <h3>
            Perfil de este proyecto: {current.name}{' '}
            {applied.edited && <span className="chip warn" title="Cambiaste ajustes solo en este proyecto">Editado</span>}
          </h3>
          <p className="muted small">Aplicado el {new Date(applied.applied_at).toLocaleString('es-MX')} · versión {applied.source_version ?? '—'}. Lo que cambies aquí solo afecta a este proyecto.</p>
          {FIELDS.map((f) => {
            const value = (current[f.section] as Record<string, unknown> | undefined)?.[f.key]
            const options =
              f.key === 'preset' && f.section === 'captions'
                ? (data?.references.caption_presets ?? []).map((id): [string, string] => [id, id])
                : f.options
            return (
              <label key={`${f.section}.${f.key}`} className="field-label">
                {f.label}
                {f.type === 'select' ? (
                  <select value={String(value ?? '')} onChange={(e) => change(f, e.target.value)}>
                    <option value="">(sin definir)</option>
                    {options?.map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type={f.type === 'number' ? 'number' : f.type === 'color' ? 'color' : 'text'}
                    step={f.step}
                    defaultValue={value === undefined ? '' : String(value)}
                    key={String(value)}
                    onBlur={(e) => String(value ?? '') !== e.target.value && change(f, e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
                      e.stopPropagation()
                    }}
                  />
                )}
              </label>
            )
          })}
          <div className="row wrap">
            <button onClick={() => void guard(() => post('/api/project/profile/reset'))} disabled={!applied.edited} title="Vuelve a copiar el perfil de origen">
              Restaurar al perfil de origen
            </button>
            <button onClick={() => void guard(() => del('/api/project/profile'))}>Quitar perfil</button>
          </div>
          <h3>Guardar como mi perfil</h3>
          <div className="row">
            <input
              type="text"
              value={saveName}
              placeholder="Nombre del perfil"
              onChange={(e) => setSaveName(e.target.value)}
              onKeyDown={(e) => e.stopPropagation()}
            />
            <button
              disabled={!saveName.trim()}
              onClick={() => void guard(async () => { await post('/api/project/profile/save', { name: saveName }); setSaveName('') })}
            >
              Guardar
            </button>
          </div>
          <p className="muted small">Se guarda con los ajustes de este proyecto y queda disponible para otros.</p>
        </>
      )}
    </section>
  )
}
