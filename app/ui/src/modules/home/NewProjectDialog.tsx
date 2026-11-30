// Nuevo proyecto: nombre, relación de aspecto, resolución y fps. No se crea nada hasta pulsar «Crear».
import { useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { ASPECTS, DEFAULT_FPS, FPS_CHOICES, aspectById, aspectName, sizeProblem } from './aspect'

export interface NewProjectSettings {
  width: number
  height: number
  fps: { num: number; den: number }
}

const CUSTOM = 'custom'

function defaultName(): string {
  const d = new Date()
  return `Proyecto ${d.toLocaleDateString('es-MX', { day: 'numeric', month: 'short' })} ${d.toLocaleTimeString('es-MX', { hour: '2-digit', minute: '2-digit' })}`
}

export function NewProjectDialog({ aspect, projectsDir, onCancel, onCreate }: {
  aspect: string
  projectsDir: string | null
  onCancel: () => void
  onCreate: (name: string, settings: NewProjectSettings) => Promise<void>
}) {
  const [name, setName] = useState(defaultName)
  const [aspectId, setAspectId] = useState(aspect)
  const [sizeIndex, setSizeIndex] = useState(0)
  const [custom, setCustom] = useState({ w: '1920', h: '1080' })
  const [fpsIndex, setFpsIndex] = useState(FPS_CHOICES.indexOf(DEFAULT_FPS))
  const [busy, setBusy] = useState(false)
  const nameInput = useRef<HTMLInputElement>(null)

  useEffect(() => {
    nameInput.current?.select()
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && !busy && onCancel()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onCancel, busy])

  const preset = aspectById(aspectId)
  const [w, h] = aspectId === CUSTOM ? [Number(custom.w), Number(custom.h)] : (preset?.sizes[sizeIndex] ?? [1920, 1080])
  const problem = (!name.trim() && 'El proyecto necesita un nombre.') || sizeProblem(w, h)
  const fps = FPS_CHOICES[fpsIndex]

  const submit = async () => {
    if (problem || busy) return
    setBusy(true)
    try {
      await onCreate(name.trim(), { width: w, height: h, fps: { num: fps.num, den: fps.den } })
    } catch {
      /* el error lo muestra el estado del proyecto, arriba */
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && !busy && onCancel()}>
      <form
        className="modal new-project"
        role="dialog"
        aria-modal="true"
        aria-label="Nuevo proyecto"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <div className="panel-head">
          <h2>Nuevo proyecto</h2>
          <button type="button" className="icon" onClick={onCancel} aria-label="Cancelar" disabled={busy}>
            <X size={16} aria-hidden />
          </button>
        </div>
        <label className="form-field">
          <span>Nombre</span>
          <input ref={nameInput} value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
        </label>
        <fieldset className="aspect-picker">
          <legend>Relación de aspecto</legend>
          {[...ASPECTS.map((a) => ({ id: a.id, hint: a.hint, ratio: a.ratio })), { id: CUSTOM, hint: 'Ancho y alto a mano', ratio: null }].map((a) => (
            <label key={a.id} className={`aspect-option ${aspectId === a.id ? 'on' : ''}`}>
              <input type="radio" name="aspect" value={a.id} checked={aspectId === a.id}
                onChange={() => {
                  setAspectId(a.id)
                  setSizeIndex(0)
                }} />
              <span className="aspect-shape" aria-hidden
                style={a.ratio ? { aspectRatio: `${a.ratio[0]} / ${a.ratio[1]}` } : { aspectRatio: '1', borderStyle: 'dashed' }} />
              <strong>{a.id === CUSTOM ? 'Personalizada' : a.id}</strong>
              <small>{a.hint}</small>
            </label>
          ))}
        </fieldset>
        <div className="row-fields">
          {aspectId === CUSTOM ? (
            <>
              <label className="form-field">
                <span>Ancho (px)</span>
                <input inputMode="numeric" value={custom.w} onChange={(e) => setCustom({ ...custom, w: e.target.value })} />
              </label>
              <label className="form-field">
                <span>Alto (px)</span>
                <input inputMode="numeric" value={custom.h} onChange={(e) => setCustom({ ...custom, h: e.target.value })} />
              </label>
            </>
          ) : (
            <label className="form-field">
              <span>Resolución</span>
              <select value={sizeIndex} onChange={(e) => setSizeIndex(Number(e.target.value))}>
                {preset?.sizes.map(([sw, sh], i) => (
                  <option key={`${sw}x${sh}`} value={i}>
                    {sw}×{sh}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="form-field">
            <span>Fotogramas por segundo</span>
            <select value={fpsIndex} onChange={(e) => setFpsIndex(Number(e.target.value))}>
              {FPS_CHOICES.map((f, i) => (
                <option key={f.label} value={i}>
                  {f.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p className="muted small">
          {problem ?? `${w}×${h} · ${aspectName(w, h)} · ${fps.label} fps.`} La resolución se puede cambiar después en el inspector
          (Proyecto); los fps, solo mientras la línea de tiempo esté vacía.
          {projectsDir && (
            <>
              {' '}Se guardará en <code>{projectsDir}</code>.
            </>
          )}
        </p>
        <div className="row end">
          <button type="button" onClick={onCancel} disabled={busy}>
            Cancelar
          </button>
          <button type="submit" className="primary" disabled={!!problem || busy} aria-busy={busy}>
            {busy ? 'Creando…' : 'Crear proyecto'}
          </button>
        </div>
      </form>
    </div>
  )
}
