import { useState } from 'react'
import { INTENT_LABEL, type Proposal } from '../../api/phase7'

interface FieldSpec {
  key: string
  label: string
  type: 'number' | 'text' | 'select'
  options?: [string, string][]
  step?: number
}

const TARGETS: [string, string][] = [['voice', 'Voz'], ['music', 'Música'], ['clip', 'Clip'], ['any', 'Audio principal']]
const FIELDS: Record<string, FieldSpec[]> = {
  remove_phrase: [
    { key: 'scope', label: 'Qué quitar', type: 'select', options: [['sentence', 'La frase'], ['seconds', 'Unos segundos']] },
    { key: 'seconds', label: 'Segundos', type: 'number', step: 0.5 },
    { key: 'direction', label: 'Hacia', type: 'select', options: [['before', 'Antes'], ['after', 'Después'], ['around', 'Alrededor']] },
  ],
  volume: [
    { key: 'target', label: 'Qué audio', type: 'select', options: TARGETS },
    { key: 'delta_db', label: 'Cambio (dB)', type: 'number', step: 1 },
  ],
  color: [
    {
      key: 'adjust', label: 'Ajuste', type: 'select',
      options: [['brighter', 'Más brillo'], ['darker', 'Menos brillo'], ['more_contrast', 'Más contraste'], ['less_contrast', 'Menos contraste'],
        ['more_saturation', 'Más saturación'], ['less_saturation', 'Menos saturación'], ['warmer', 'Más cálido'], ['cooler', 'Más frío']],
    },
  ],
  caption_text: [{ key: 'text', label: 'Texto nuevo', type: 'text' }],
  caption_speaker: [{ key: 'speaker', label: 'Quién habla', type: 'text' }],
  add_graphic: [
    { key: 'template', label: 'Gráfico', type: 'select', options: [['title', 'Título'], ['lower_third', 'Rótulo'], ['highlight', 'Resaltado'], ['card', 'Tarjeta'], ['counter', 'Contador']] },
    { key: 'text', label: 'Texto', type: 'text' },
    { key: 'seconds', label: 'Duración (s)', type: 'number', step: 0.5 },
  ],
  speed: [{ key: 'factor', label: 'Velocidad (×)', type: 'number', step: 0.05 }],
  zoom: [{ key: 'amount', label: 'Acercamiento (×)', type: 'number', step: 0.1 }],
  fade: [
    { key: 'edge', label: 'Dónde', type: 'select', options: [['in', 'Entrada'], ['out', 'Salida']] },
    { key: 'seconds', label: 'Segundos', type: 'number', step: 0.1 },
  ],
  transition: [
    { key: 'kind', label: 'Tipo', type: 'select', options: [['crossfade', 'Fundido cruzado'], ['fadeblack', 'A negro'], ['fadewhite', 'A blanco'], ['wipe', 'Cortinilla'], ['slide', 'Deslizar']] },
  ],
}

const STATUS_LABEL: Record<string, string> = {
  proposed: 'Propuesta', blocked: 'No aplicable', note: 'Solo nota', applied: 'Aplicada', reverted: 'Revertida', rejected: 'Descartada',
}
const secs = (v: number | undefined) => (v === undefined ? '—' : v.toFixed(1).replace('.', ','))

interface Props {
  p: Proposal
  selected: boolean
  confirmed: boolean
  onSelect: (on: boolean) => void
  onConfirm: (on: boolean) => void
  onRevise: (intent: string | null, params: Record<string, unknown>) => Promise<void>
  onApply: () => void
  onPreview: () => void
  onReject: () => void
  onRevert: () => void
}

/** Una propuesta de la IA para un comentario: qué entendió, qué cambiaría, avisos y las acciones (aplicar, vista previa, revertir). */
export function ProposalCard({ p, selected, confirmed, onSelect, onConfirm, onRevise, onApply, onPreview, onReject, onRevert }: Props) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState<Record<string, unknown>>({})
  const [intent, setIntent] = useState(p.interpretation.intent)
  const it = p.interpretation
  const fields = FIELDS[intent] ?? []
  const open = p.status === 'proposed' || p.status === 'note' || p.status === 'blocked' || p.status === 'reverted'
  const applicable = p.status === 'proposed' || p.status === 'note' || p.status === 'reverted'
  const value = (k: string) => draft[k] ?? (intent === it.intent ? it.params[k] : undefined) ?? ''
  const flags = p.flags

  return (
    <div className={`proposal ${p.status}`} data-testid="proposal">
      <div className="row wrap small">
        <strong>{INTENT_LABEL[it.intent] ?? it.label}</strong>
        <span className="chip info" title={it.source === 'llm' ? 'Interpretado con el modelo de lenguaje local' : it.source === 'user' ? 'Ajustado por ti' : 'Interpretado por reglas'}>
          {it.source === 'llm' ? 'Modelo local' : it.source === 'user' ? 'Tuyo' : 'Reglas'} · {Math.round(it.confidence * 100)} %
        </span>
        <span className={`chip ${p.status === 'applied' ? 'ok' : p.status === 'blocked' ? 'bad' : p.status === 'proposed' ? 'warn' : 'off'}`}>{STATUS_LABEL[p.status]}</span>
        {flags.destructive && <span className="chip bad" title="Quita bastante material">Destructivo</span>}
        {flags.multi_track && <span className="chip warn" title="Toca varias pistas a la vez">Varias pistas</span>}
        {flags.ambiguous && <span className="chip warn" title="La lectura del comentario no es segura">Ambiguo</span>}
      </div>
      {it.rationale && <p className="muted small">{it.rationale}</p>}
      {p.blocked_reason && <p className="warn-text small">{p.blocked_reason}</p>}
      {it.question && <p className="small">❓ {it.question}</p>}
      {p.summary.length > 0 && (
        <ul className="summary small">
          {p.summary.map((s) => (
            <li key={s}>{s}</li>
          ))}
        </ul>
      )}
      {p.status === 'proposed' && p.impact.timeline_before_s !== undefined && (
        <p className="muted small">
          Duración del montaje: {secs(p.impact.timeline_before_s)} s → <strong>{secs(p.impact.timeline_after_s)} s</strong>
          {p.impact.removed_s ? ` (quita ${secs(p.impact.removed_s)} s)` : ''}
        </p>
      )}

      {open && p.needs_confirmation && (
        <label className="check confirm">
          <input type="checkbox" checked={confirmed} onChange={(e) => onConfirm(e.target.checked)} />
          <span>
            Confirmo este cambio. {p.confirm_reasons.map((r) => (
              <em key={r}> {r}</em>
            ))}
          </span>
        </label>
      )}

      {open && editing && (
        <div className="param-editor">
          <label className="field-label">
            Tipo de cambio
            <select value={intent} onChange={(e) => { setIntent(e.target.value); setDraft({}) }}>
              {Object.entries(INTENT_LABEL).map(([k, v]) => (
                <option key={k} value={k}>{v}</option>
              ))}
            </select>
          </label>
          {fields.map((f) => (
            <label key={f.key} className="field-label">
              {f.label}
              {f.type === 'select' ? (
                <select value={String(value(f.key))} onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })}>
                  {f.options!.map(([k, v]) => (
                    <option key={k} value={k}>{v}</option>
                  ))}
                </select>
              ) : (
                <input
                  type={f.type}
                  step={f.step}
                  value={String(value(f.key))}
                  onChange={(e) => setDraft({ ...draft, [f.key]: f.type === 'number' ? Number(e.target.value) : e.target.value })}
                  onKeyDown={(e) => e.stopPropagation()}
                />
              )}
            </label>
          ))}
          <div className="row">
            <button className="primary" onClick={() => void onRevise(intent !== it.intent ? intent : null, draft).then(() => { setEditing(false); setDraft({}) })}>
              Recalcular
            </button>
            <button onClick={() => { setEditing(false); setDraft({}); setIntent(it.intent) }}>Cancelar</button>
          </div>
        </div>
      )}

      <div className="row wrap">
        {applicable && p.ops.length > 0 && (
          <label className="check" title="Incluir en «Aplicar seleccionadas»">
            <input type="checkbox" checked={selected} onChange={(e) => onSelect(e.target.checked)} /> En el lote
          </label>
        )}
        <span className="spacer" />
        {open && !editing && <button onClick={() => setEditing(true)}>Ajustar</button>}
        {applicable && p.ops.length > 0 && <button onClick={onPreview} title="Genera un video de baja resolución con el cambio, sin tocar el proyecto">Vista previa</button>}
        {applicable && (
          <button className="primary" disabled={p.needs_confirmation && !confirmed} onClick={onApply}>
            {p.status === 'note' ? 'Marcar como atendido' : 'Aplicar'}
          </button>
        )}
        {open && <button onClick={onReject}>Descartar</button>}
        {p.status === 'applied' && <button onClick={onRevert}>Revertir</button>}
      </div>
    </div>
  )
}
