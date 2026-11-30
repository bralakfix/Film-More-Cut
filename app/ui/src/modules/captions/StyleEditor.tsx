import { useEffect, useState } from 'react'
import { ApiError, del, post } from '../../api/client'
import type { CaptionStyle, FontFamily, StylePreset } from '../../api/types'
import { useApi } from '../../shared/useApi'
import { useProject } from '../../state/project'
import { useEditor } from '../editor/EditorContext'
import { ColorField, NumberField } from '../inspector/Fields'
import { StylePreview } from './StylePreview'
import { applyPayload, changedKeys, choosePreset, isDirty, resolveConflicts, setField, type StyleKey } from './styleDraft'
import { useStyleDraft } from './styleDraftStore'

const POSITIONS = { bottom: 'Abajo', middle: 'Centro', top: 'Arriba', custom: 'Libre (arrástralos en el visor)' } as const
const MODES = {
  conventional: 'Convencional (frase completa)',
  highlight: 'Palabra resaltada',
  word: 'Palabra por palabra',
} as const
const ANIM_IN = { none: 'Ninguna', fade: 'Aparecer', pop: 'Rebote' } as const
const ANIM_OUT = { none: 'Ninguna', fade: 'Desvanecer' } as const

/** Nombre de cada campo en los avisos de conflicto. */
const FIELD_LABELS: Partial<Record<StyleKey, string>> = {
  font: 'fuente', size: 'tamaño', bold: 'negrita', italic: 'cursiva', uppercase: 'mayúsculas', color: 'color del texto',
  highlight_color: 'color del resalte', highlight_scale: 'escala del resalte', outline_color: 'color del contorno',
  outline: 'contorno', shadow: 'sombra', shadow_color: 'color de la sombra', box: 'caja de fondo', box_color: 'color de la caja',
  box_opacity: 'opacidad de la caja', position: 'ubicación', pos_x: 'posición libre', pos_y: 'posición libre',
  margin_v: 'margen vertical', margin_h: 'margen lateral', safe_area: 'área segura', mode: 'modo',
  max_chars: 'caracteres por línea', max_lines: 'líneas máximas', animation_in: 'animación de entrada',
  animation_out: 'animación de salida', speaker_names: 'nombre del hablante',
}

/** Estilo único de los subtítulos del proyecto: presets, controles y estilos propios guardados. Los cambios se prueban
 *  en un borrador con su vista previa y solo llegan al proyecto con «Aplicar» (etapa 8 original del plan A–H, F). */
export function StyleEditor() {
  const ed = useEditor()
  const { setError, project } = useProject()
  const catalog = useApi<{ presets: StylePreset[]; fonts: FontFamily[] }>('/api/captions/styles')
  const [saveName, setSaveName] = useState('')
  const [busy, setBusy] = useState(false)
  const projectStyle = ed.captions?.style
  const projectVersion = project?.version ?? 0
  /** Tras «Aplicar», la versión y el estilo de antes: se espera hasta que llegue el estilo de una versión posterior. */
  const [waiting, setWaiting] = useState<{ version: number; style: CaptionStyle | undefined } | null>(null)
  const store = useStyleDraft(project?.path ?? null, projectStyle)
  useEffect(() => {
    if (waiting === null) return
    if (projectVersion > waiting.version && projectStyle !== waiting.style) return setWaiting(null)
    const id = window.setTimeout(() => setWaiting(null), 5000) // por si el aviso de la versión nueva no llega
    return () => window.clearTimeout(id)
  }, [waiting, projectVersion, projectStyle])
  const draft = store.draft
  if (!projectStyle || !draft) return <p className="muted small">Cargando estilo…</p>
  const s = draft.values
  const presets = catalog.data?.presets ?? []
  const fonts = catalog.data?.fonts ?? ed.fonts
  const current = presets.find((p) => p.id === s.preset)
  const dirty = isDirty(draft)
  const payload = applyPayload(draft)
  const pending = changedKeys(draft).filter((k) => k !== 'name' && k !== 'preset').length
  const locked = busy || waiting !== null
  const { width, height } = project?.document.settings ?? { width: 16, height: 9 }

  // Todo cambio va al borrador (también mientras se arrastra un control): nada se guarda hasta «Aplicar».
  const edit = (patch: Partial<CaptionStyle>) =>
    store.update((d) => (Object.entries(patch) as [StyleKey, never][]).reduce((acc, [k, v]) => setField(acc, k, v), d))
  const num = (key: keyof CaptionStyle) => (v: number) => edit({ [key]: v } as Partial<CaptionStyle>)
  const color = (key: keyof CaptionStyle) => (hex: string) => edit({ [key]: hex } as Partial<CaptionStyle>)
  const check = (key: keyof CaptionStyle) => (e: React.ChangeEvent<HTMLInputElement>) => edit({ [key]: e.target.checked } as Partial<CaptionStyle>)

  const apply = async () => {
    if (!payload) return
    setError(null)
    setBusy(true)
    try {
      await post('/api/project/captions/style', payload)
      // El borrador NO se toca aquí: se reconcilia (rebase) cuando llega el estilo del proyecto. Si se marcara ya como
      // aplicado y el proyecto cambiara entre medias (p. ej. Ctrl+Z), la base quedaría desfasada y el siguiente
      // «Aplicar» enviaría solo parte del borrador (visto en la prueba de la etapa 8). Hasta entonces, botones quietos.
      setWaiting({ version: projectVersion, style: projectStyle })
    } catch (e) {
      // «El estilo no cambia»: el proyecto ya tenía este estilo (p. ej. tras redondear un valor); no hay nada que guardar.
      if (e instanceof ApiError && e.code.endsWith('no_change')) store.reset(projectStyle)
      else setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="style-editor">
      <StylePreview style={s} text={store.sample} fonts={fonts} aspect={width / height} />
      <label className="select-field">
        Texto de muestra
        <input value={store.sample} maxLength={300} onChange={(e) => store.setSample(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
        <span className="muted small">Las líneas se parten solas, igual que al exportar (según «Caracteres por línea» y «Líneas máximas»).</span>
      </label>

      <div className={`style-draft-bar ${dirty ? 'dirty' : ''}`} role="status">
        <span className="small">
          {waiting ? 'Aplicando…' : draft.conflicts.length ? 'Hay cambios en el proyecto que chocan con el borrador' : dirty ?`Cambios sin aplicar${pending ? ` (${pending})` : ''}` : 'Sin cambios pendientes'}
        </span>
        <button onClick={() => store.reset(projectStyle)} disabled={locked || (!dirty && !draft.conflicts.length)} title="Descartar el borrador y volver al estilo del proyecto">
          Cancelar
        </button>
        <button className="primary" onClick={() => void apply()} disabled={locked || !payload} aria-busy={locked} title="Llevar el borrador al proyecto (se deshace con Ctrl+Z)">
          Aplicar
        </button>
      </div>
      {draft.conflicts.length > 0 && (
        <div className="style-conflict" role="alert">
          <p className="small">
            Mientras probabas el estilo, el proyecto cambió en {draft.conflicts.map((c) => `«${FIELD_LABELS[c.key] ?? c.key}» (proyecto: ${String(c.project)}; borrador: ${String(c.draft)})`).join(', ')}. Elige
            con cuál te quedas antes de aplicar; el resto de tus cambios se conserva.
          </p>
          <div className="row">
            <button onClick={() => store.update((d) => resolveConflicts(d, 'draft'))}>Mantener mis cambios</button>
            <button onClick={() => store.update((d) => resolveConflicts(d, 'project'))}>Usar los del proyecto</button>
          </div>
        </div>
      )}

      <label className="select-field">
        Estilo guardado
        <select
          value={presets.some((p) => p.id === s.preset) ? s.preset : ''}
          onChange={(e) => {
            const p = presets.find((x) => x.id === e.target.value)
            if (p) store.update((d) => choosePreset(d, p.style))
          }}
        >
          {!presets.some((p) => p.id === s.preset) && <option value="">Personalizado</option>}
          {presets.map((p) => (
            <option key={p.id} value={p.id}>
              {p.style.name}
              {p.builtin ? '' : ' (mío)'}
            </option>
          ))}
        </select>
        {current?.description && <span className="muted small">{current.description}</span>}
      </label>

      <h3>Texto</h3>
      <label className="select-field">
        Modo
        <select value={s.mode} onChange={(e) => edit({ mode: e.target.value as CaptionStyle['mode'] })}>
          {Object.entries(MODES).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </label>
      <label className="select-field">
        Fuente
        <select value={s.font} onChange={(e) => edit({ font: e.target.value })}>
          {fonts.map((f) => (
            <option key={f.family} value={f.family}>
              {f.family}
            </option>
          ))}
        </select>
      </label>
      <div className="row wrap">
        <label className="check">
          <input type="checkbox" checked={s.bold} onChange={check('bold')} /> Negrita
        </label>
        <label className="check">
          <input type="checkbox" checked={s.italic} onChange={check('italic')} /> Cursiva
        </label>
        <label className="check">
          <input type="checkbox" checked={s.uppercase} onChange={check('uppercase')} /> Mayúsculas
        </label>
      </div>
      <NumberField label="Tamaño" unit="% alto" min={2} max={15} step={0.1} value={s.size} onCommit={num('size')} onLive={num('size')} />
      <NumberField label="Caracteres por línea" min={12} max={80} step={1} value={s.max_chars} onCommit={num('max_chars')} onLive={num('max_chars')} />
      <NumberField label="Líneas máximas" min={1} max={3} step={1} value={s.max_lines} onCommit={num('max_lines')} onLive={num('max_lines')} />

      <h3>Color y contorno</h3>
      <div className="color-grid">
        <ColorField label="Texto" value={s.color} onCommit={color('color')} onLive={color('color')} />
        <ColorField label="Resalte" value={s.highlight_color} onCommit={color('highlight_color')} onLive={color('highlight_color')} />
        <ColorField label="Contorno" value={s.outline_color} onCommit={color('outline_color')} onLive={color('outline_color')} />
        <ColorField label="Sombra" value={s.shadow_color} onCommit={color('shadow_color')} onLive={color('shadow_color')} />
        <ColorField label="Caja" value={s.box_color} onCommit={color('box_color')} onLive={color('box_color')} />
      </div>
      <NumberField label="Contorno" unit="× tamaño" min={0} max={0.5} step={0.01} value={s.outline} onCommit={num('outline')} onLive={num('outline')} />
      <NumberField label="Sombra" unit="× tamaño" min={0} max={0.5} step={0.01} value={s.shadow} onCommit={num('shadow')} onLive={num('shadow')} />
      <NumberField label="Escala del resalte" unit="×" min={1} max={1.5} step={0.01} value={s.highlight_scale} onCommit={num('highlight_scale')} onLive={num('highlight_scale')} />
      <label className="check">
        <input type="checkbox" checked={s.box} onChange={check('box')} /> Caja de fondo detrás del texto
      </label>
      {s.box && <NumberField label="Opacidad de la caja" min={0} max={1} step={0.05} value={s.box_opacity} onCommit={num('box_opacity')} onLive={num('box_opacity')} />}
      {s.box && <p className="muted small">Con caja de fondo no se dibuja la sombra (igual que al exportar).</p>}

      <h3>Posición</h3>
      <label className="select-field">
        Ubicación
        <select value={s.position} onChange={(e) => edit({ position: e.target.value as CaptionStyle['position'] })}>
          {Object.entries(POSITIONS).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </label>
      <NumberField label="Margen vertical" unit="%" min={0} max={40} step={0.5} value={s.margin_v} onCommit={num('margin_v')} onLive={num('margin_v')} />
      <NumberField label="Margen lateral" unit="%" min={0} max={40} step={0.5} value={s.margin_h} onCommit={num('margin_h')} onLive={num('margin_h')} />
      <NumberField label="Área segura" unit="%" min={0} max={15} step={0.5} value={s.safe_area} onCommit={num('safe_area')} onLive={num('safe_area')} />

      <h3>Animación</h3>
      <div className="row">
        <label className="select-field grow">
          Entrada
          <select value={s.animation_in} onChange={(e) => edit({ animation_in: e.target.value as CaptionStyle['animation_in'] })}>
            {Object.entries(ANIM_IN).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label className="select-field grow">
          Salida
          <select value={s.animation_out} onChange={(e) => edit({ animation_out: e.target.value as CaptionStyle['animation_out'] })}>
            {Object.entries(ANIM_OUT).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
      </div>

      <h3>Guardar este estilo</h3>
      <div className="row">
        <input value={saveName} onChange={(e) => setSaveName(e.target.value)} placeholder="Nombre del estilo" aria-label="Nombre del estilo" />
        <button
          disabled={!saveName.trim()}
          onClick={() =>
            void (async () => {
              try {
                // Se guarda el estilo del borrador; el proyecto no cambia hasta «Aplicar».
                const saved = await post<{ id: string; style: CaptionStyle }>('/api/captions/styles', { name: saveName.trim(), style: s })
                edit({ preset: saved.id, name: saveName.trim() })
                setSaveName('')
                await catalog.reload()
              } catch (e) {
                setError(e instanceof Error ? e.message : String(e))
              }
            })()
          }
        >
          Guardar
        </button>
      </div>
      {current && !current.builtin && (
        <button
          className="danger"
          onClick={() =>
            void (async () => {
              try {
                await del(`/api/captions/styles/${current.id}`)
                await catalog.reload()
              } catch (e) {
                setError(e instanceof Error ? e.message : String(e))
              }
            })()
          }
        >
          Eliminar «{current.style.name}»
        </button>
      )}
      <p className="muted small">
        Los cambios se prueban en la muestra de arriba y llegan a todos los subtítulos del proyecto al pulsar «Aplicar» (se
        deshace con Ctrl+Z). «Cancelar» vuelve al estilo del proyecto. Los tamaños son porcentajes de la altura del video,
        así que el estilo se ve igual en 1080p, 4K o vertical.
      </p>
    </div>
  )
}
