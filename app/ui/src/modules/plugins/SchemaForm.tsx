import { useEffect, useState } from 'react'
import type { PluginParam, PluginSchema } from '../../api/types'
import { ColorField, NumberField } from '../inspector/Fields'

/** Paso de un deslizador según su rango (enteros de 1 en 1; decimales en ~200 pasos). */
export function stepFor(p: PluginParam): number {
  if (p.type === 'integer') return 1
  const span = (p.maximum ?? 1) - (p.minimum ?? 0)
  const raw = span / 200
  const pow = 10 ** Math.floor(Math.log10(raw || 1))
  return Math.max(0.001, Math.round(raw / pow) * pow)
}

function TextField({ label, value, max, onCommit, disabled }: { label: string; value: string; max: number; onCommit: (v: string) => void; disabled?: boolean }) {
  const [draft, setDraft] = useState(value)
  useEffect(() => setDraft(value), [value])
  const commit = () => draft !== value && onCommit(draft)
  const long = max > 80
  return (
    <label className="field text-field">
      <span className="field-label">{label}</span>
      {long ? (
        <textarea
          value={draft}
          maxLength={max}
          rows={2}
          disabled={disabled}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => e.stopPropagation()}
        />
      ) : (
        <input
          type="text"
          value={draft}
          maxLength={max}
          disabled={disabled}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === 'Enter') commit()
            e.stopPropagation()
          }}
        />
      )}
    </label>
  )
}

interface Props {
  schema: PluginSchema | null | undefined
  values: Record<string, unknown>
  disabled?: boolean
  /** Recibe solo lo que cambió: {nombre: valor}. */
  onCommit: (patch: Record<string, unknown>) => void
}

/** Formulario de los parámetros de un plugin, generado a partir de su `config_schema` (números, textos, colores, opciones). */
export function SchemaForm({ schema, values, disabled, onCommit }: Props) {
  const entries = Object.entries(schema?.properties ?? {})
  if (entries.length === 0) return <p className="muted small">Este elemento no tiene parámetros.</p>
  return (
    <div className="schema-form">
      {entries.map(([name, spec]) => {
        const label = spec.title ?? name
        const value = values[name] ?? spec.default
        if (spec.type === 'number' || spec.type === 'integer') {
          return (
            <NumberField
              key={name}
              label={label}
              value={Number(value)}
              min={spec.minimum ?? 0}
              max={spec.maximum ?? 1}
              step={stepFor(spec)}
              disabled={disabled}
              isDefault={values[name] === undefined || values[name] === spec.default}
              onCommit={(v) => onCommit({ [name]: spec.type === 'integer' ? Math.round(v) : v })}
              onReset={() => onCommit({ [name]: null })}
            />
          )
        }
        if (spec.type === 'boolean') {
          return (
            <label key={name} className="check">
              <input type="checkbox" checked={value === true} disabled={disabled} onChange={(e) => onCommit({ [name]: e.target.checked })} />
              {label}
            </label>
          )
        }
        if (spec.enum) {
          return (
            <label key={name} className="select-field">
              {label}
              <select value={String(value)} disabled={disabled} onChange={(e) => onCommit({ [name]: e.target.value })}>
                {spec.enum.map((o) => (
                  <option key={o} value={o}>
                    {o}
                  </option>
                ))}
              </select>
            </label>
          )
        }
        if (spec.format === 'color') {
          return <ColorField key={name} label={label} value={String(value)} onCommit={(hex) => onCommit({ [name]: hex.toLowerCase() })} />
        }
        return (
          <TextField key={name} label={label} value={String(value ?? '')} max={spec.maxLength ?? 80} disabled={disabled} onCommit={(v) => onCommit({ [name]: v })} />
        )
      })}
    </div>
  )
}
