import { useCallback, useEffect, useState } from 'react'
import { api, bridge, del, patch, post } from '../../api/client'
import type { Effective, MemoryRule, RuleList, RuleScope, SettingSpec } from '../../api/phase7'
import { useProject } from '../../state/project'

const SCOPE_HELP: Record<RuleScope, string> = {
  global: 'Vale para todos tus proyectos.',
  channel: 'Solo para proyectos con ese canal o tipo de video.',
  project: 'Solo para este proyecto.',
  once: 'Se usa una vez y se gasta.',
  experimental: 'A prueba: solo cuenta si activas los experimentos.',
}

const show = (v: unknown): string => (Array.isArray(v) ? v.join(', ') : typeof v === 'number' ? String(v).replace('.', ',') : String(v))

/** Memoria de estilo: reglas por ámbito (archivos .md), propuestas aprendidas por aprobar y ajustes que valen ahora. */
export function MemoryPanel() {
  const { project, setError } = useProject()
  const [data, setData] = useState<RuleList | null>(null)
  const [eff, setEff] = useState<Effective | null>(null)
  const [adding, setAdding] = useState(false)
  const version = project?.version

  const reload = useCallback(async () => {
    try {
      const [r, e] = await Promise.all([api<RuleList>('/api/memory/rules'), api<Effective>('/api/memory/effective')])
      setData(r)
      setEff(e)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [setError])
  useEffect(() => {
    void reload()
  }, [reload, version])

  const guard = async (fn: () => Promise<unknown>) => {
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
    void reload()
  }

  const proposed = data?.rules.filter((r) => r.status === 'proposed') ?? []
  const mine = data?.rules.filter((r) => r.status !== 'proposed' && r.status !== 'rejected') ?? []
  const rejected = data?.rules.filter((r) => r.status === 'rejected') ?? []

  return (
    <section className="side-panel memory">
      <div className="panel-head">
        <h2>Memoria de estilo</h2>
        <span className="muted small">{mine.filter((r) => r.status === 'active').length} activas</span>
      </div>
      <p className="muted small">
        Aquí quedan tus preferencias. Cuando corriges lo mismo varias veces, el programa te <strong>propone</strong> una regla; nunca se activa sin tu
        aprobación. Cada regla es un archivo de texto (.md) que también puedes leer y editar a mano.
      </p>

      {proposed.length > 0 && (
        <>
          <h3>Propuestas por aprobar ({proposed.length})</h3>
          {proposed.map((r) => (
            <ProposedCard key={r.id} rule={r} channel={eff?.channel ?? null} onAct={guard} />
          ))}
        </>
      )}

      <h3>Ajustes que valen ahora</h3>
      {eff && Object.keys(eff.settings).length === 0 && <p className="muted small">Todavía no hay ajustes guardados: se usan los valores de fábrica.</p>}
      <ul className="effective small">
        {eff &&
          Object.entries(eff.settings).map(([k, s]) => (
            <li key={k}>
              <span>{s.label}</span>
              <strong>{show(s.value)}</strong>
              <span className="chip info" title="De dónde sale este valor">{SOURCE_LABEL[s.source] ?? s.source}</span>
            </li>
          ))}
      </ul>
      {eff && eff.instructions.length > 0 && (
        <>
          <h3>Instrucciones para la IA</h3>
          <ul className="effective small">
            {eff.instructions.map((i) => (
              <li key={i.rule_id}>
                <span>{i.text}</span>
                <span className="chip info">{SOURCE_LABEL[i.scope] ?? i.scope}</span>
              </li>
            ))}
          </ul>
        </>
      )}

      <h3>Mis reglas</h3>
      {mine.length === 0 && <p className="muted small">Aún no tienes reglas.</p>}
      {mine.map((r) => (
        <RuleCard key={r.id} rule={r} specs={data!.settings} onAct={guard} />
      ))}
      {adding ? (
        <NewRule data={data!} channel={eff?.channel ?? null} onDone={() => { setAdding(false); void reload() }} onCancel={() => setAdding(false)} />
      ) : (
        <button onClick={() => setAdding(true)}>+ Nueva regla</button>
      )}

      {rejected.length > 0 && (
        <details>
          <summary className="small">Propuestas rechazadas ({rejected.length})</summary>
          <p className="muted small">No se vuelven a proponer. Bórralas si quieres que el programa pueda sugerirlas otra vez.</p>
          {rejected.map((r) => (
            <div key={r.id} className="row small">
              <span>{r.title}</span>
              <span className="spacer" />
              <button onClick={() => void guard(() => del(`/api/memory/rules/${r.id}`))}>Olvidar</button>
            </div>
          ))}
        </details>
      )}

      {data && data.problems.length > 0 && (
        <div className="banner small">
          <strong>Archivos que no se pudieron leer:</strong>
          {data.problems.map((p) => (
            <div key={p.path}>
              {p.path.split(/[\\/]/).slice(-2).join('/')}: {p.reason}
            </div>
          ))}
        </div>
      )}

      <h3>Opciones</h3>
      <label className="check">
        <input
          type="checkbox"
          checked={!!data?.experiments}
          onChange={(e) => void guard(() => post('/api/memory/experiments', { enabled: e.target.checked }))}
        />
        Usar también las reglas experimentales
      </label>
      {data && (
        <p className="muted small">
          Carpeta de las reglas: <code>{data.folder}</code>{' '}
          {bridge().revealPath && (
            <button className="link" onClick={() => void bridge().revealPath!(data.folder)}>
              Mostrar
            </button>
          )}
        </p>
      )}
    </section>
  )
}

const SOURCE_LABEL: Record<string, string> = {
  once: 'solo esta vez', project: 'proyecto', profile: 'perfil', channel: 'canal', experimental: 'experimental', global: 'global',
}

function ProposedCard({ rule, channel, onAct }: { rule: MemoryRule; channel: string | null; onAct: (fn: () => Promise<unknown>) => Promise<void> }) {
  const [scope, setScope] = useState<RuleScope>(rule.scope)
  const key = scope === 'channel' ? (rule.scope === 'channel' ? rule.scope_key : channel) : scope === 'project' ? rule.scope_key : null
  const missing = scope === 'channel' && !key
  return (
    <div className="rule proposed" data-testid="proposed-rule">
      <div className="row wrap small">
        <strong>{rule.title}</strong>
        <span className="chip warn">Por aprobar</span>
        {rule.evidence?.count && <span className="chip info">{rule.evidence.count} correcciones</span>}
      </div>
      <p className="small">{rule.text}</p>
      <label className="field-label">
        ¿Dónde debe valer?
        <select value={scope} onChange={(e) => setScope(e.target.value as RuleScope)}>
          <option value="global">En todos mis proyectos</option>
          <option value="channel">En este canal o tipo de video</option>
          <option value="project">Solo en este proyecto</option>
          <option value="experimental">A prueba (experimental)</option>
        </select>
      </label>
      <p className="muted small">{SCOPE_HELP[scope]}{missing ? ' Indica antes el canal en la pestaña Perfil.' : ''}</p>
      <div className="row wrap">
        <button className="primary" disabled={missing} onClick={() => void onAct(() => post(`/api/memory/rules/${rule.id}/status`, { status: 'active', scope, scope_key: key }))}>
          Activar
        </button>
        <button onClick={() => void onAct(() => post(`/api/memory/rules/${rule.id}/status`, { status: 'rejected' }))}>No, gracias</button>
      </div>
    </div>
  )
}

function RuleCard({ rule, specs, onAct }: { rule: MemoryRule; specs: Record<string, SettingSpec>; onAct: (fn: () => Promise<unknown>) => Promise<void> }) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(rule.kind === 'instruction' ? rule.text : String(rule.value ?? ''))
  const spec = rule.key ? specs[rule.key] : undefined
  const active = rule.status === 'active'
  const save = () => {
    const value = rule.kind === 'setting' ? (spec?.type === 'number' ? Number(text) : spec?.type === 'list' ? text.split(',').map((s) => s.trim()).filter(Boolean) : text) : undefined
    void onAct(() => patch(`/api/memory/rules/${rule.id}`, rule.kind === 'instruction' ? { text, title: text.slice(0, 60) } : { value })).then(() => setEditing(false))
  }
  return (
    <div className={`rule ${rule.status}`} data-testid="rule">
      <div className="row wrap small">
        <strong>{rule.title}</strong>
        <span className="chip info">{rule.scope_label}{rule.scope_key && rule.scope !== 'once' ? `: ${rule.scope_key}` : ''}</span>
        {rule.source === 'learned' && <span className="chip" title="Aprendida de tus correcciones y aprobada por ti">Aprendida</span>}
        {!active && <span className="chip off">{rule.status === 'used' ? 'Gastada' : 'Desactivada'}</span>}
      </div>
      {rule.kind === 'setting' && !editing && (
        <p className="small">
          {rule.label}: <strong>{show(rule.value)}</strong>
        </p>
      )}
      {rule.kind === 'instruction' && !editing && <p className="small">{rule.text}</p>}
      {editing && (
        <div className="row">
          {spec?.type === 'choice' ? (
            <select value={text} onChange={(e) => setText(e.target.value)}>
              {spec.choices.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          ) : (
            <input
              type={spec?.type === 'number' ? 'number' : 'text'}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') save()
                e.stopPropagation()
              }}
            />
          )}
          <button className="primary" onClick={save}>Guardar</button>
          <button onClick={() => setEditing(false)}>Cancelar</button>
        </div>
      )}
      <div className="row wrap">
        <button onClick={() => setEditing(true)}>Editar</button>
        <button onClick={() => void onAct(() => post(`/api/memory/rules/${rule.id}/status`, { status: active ? 'disabled' : 'active' }))}>
          {active ? 'Desactivar' : 'Activar'}
        </button>
        <button onClick={() => void onAct(() => del(`/api/memory/rules/${rule.id}`))}>Borrar</button>
        <span className="spacer" />
        <code className="muted small" title="Archivo de la regla">{rule.id}.md</code>
      </div>
    </div>
  )
}

function NewRule({ data, channel, onDone, onCancel }: { data: RuleList; channel: string | null; onDone: () => void; onCancel: () => void }) {
  const { setError } = useProject()
  const [kind, setKind] = useState<'instruction' | 'setting'>('instruction')
  const [scope, setScope] = useState<RuleScope>('global')
  const [key, setKey] = useState(Object.keys(data.settings)[0])
  const [value, setValue] = useState('')
  const [text, setText] = useState('')
  const spec = data.settings[key]
  const save = async () => {
    const parsed = spec.type === 'number' ? Number(value) : spec.type === 'list' ? value.split(',').map((s) => s.trim()).filter(Boolean) : value
    try {
      await post('/api/memory/rules', kind === 'instruction' ? { scope, kind, text } : { scope, kind, key, value: parsed })
      onDone()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }
  return (
    <div className="rule">
      <label className="field-label">
        Tipo
        <select value={kind} onChange={(e) => setKind(e.target.value as 'instruction' | 'setting')}>
          <option value="instruction">Instrucción en palabras (la lee la IA)</option>
          <option value="setting">Ajuste con un valor</option>
        </select>
      </label>
      <label className="field-label">
        Ámbito
        <select value={scope} onChange={(e) => setScope(e.target.value as RuleScope)}>
          {(['global', 'channel', 'project', 'once', 'experimental'] as RuleScope[]).map((s) => (
            <option key={s} value={s} disabled={s === 'channel' && !channel}>
              {data.scopes[s]}
              {s === 'channel' && channel ? ` (${channel})` : ''}
            </option>
          ))}
        </select>
      </label>
      <p className="muted small">{SCOPE_HELP[scope]}</p>
      {kind === 'instruction' ? (
        <textarea value={text} rows={3} maxLength={600} placeholder="p. ej. Evita el tono demasiado formal en los títulos." onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
      ) : (
        <>
          <select value={key} onChange={(e) => { setKey(e.target.value); setValue('') }}>
            {Object.entries(data.settings).map(([k, s]) => (
              <option key={k} value={k}>
                {s.label}
              </option>
            ))}
          </select>
          {spec.type === 'choice' ? (
            <select value={value} onChange={(e) => setValue(e.target.value)}>
              <option value="" disabled>Elige…</option>
              {spec.choices.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          ) : (
            <input
              type={spec.type === 'number' ? 'number' : 'text'}
              value={value}
              placeholder={spec.type === 'list' ? `Separadas por comas: ${spec.choices.slice(0, 3).join(', ')}` : spec.lo !== null ? `${spec.lo} a ${spec.hi}` : ''}
              onChange={(e) => setValue(e.target.value)}
              onKeyDown={(e) => e.stopPropagation()}
            />
          )}
        </>
      )}
      <div className="row">
        <button className="primary" disabled={kind === 'instruction' ? !text.trim() : !value.trim()} onClick={() => void save()}>Guardar regla</button>
        <button onClick={onCancel}>Cancelar</button>
      </div>
    </div>
  )
}
