import type { AiOp } from '../../api/types'
import { Check, X } from 'lucide-react'
import { Chip } from '../../shared/Chip'
import { CATEGORY_LABEL, STATUS_LABEL, confidenceTone, formatClock, formatDuration, opSeconds } from './helpers'

interface Props {
  op: AiOp
  /** Dónde cae en la línea de tiempo actual; vacío si el tramo no está en el montaje. */
  ranges: [number, number][]
  reviewBelow: number
  locked: boolean
  onDecide: (status: 'accepted' | 'rejected' | 'proposed') => void
  onGo: () => void
}

const TONE: Record<AiOp['category'], string> = { silence: 'info', filler: 'warn', repetition: 'warn', false_start: 'bad' }

/** Un cambio propuesto: qué se quita, por qué, con qué confianza, y botones para aceptarlo o rechazarlo. */
export function OpRow({ op, ranges, reviewBelow, locked, onDecide, onGo }: Props) {
  const tone = confidenceTone(op.confidence, reviewBelow)
  const p = op.params
  const llm = p.llm
  const first = ranges[0]
  return (
    <li className={`ai-op ${op.status} conf-${tone}`}>
      <div className="ai-op-head">
        <Chip text={CATEGORY_LABEL[op.category]} tone={TONE[op.category]} />
        <button className="link ai-time" onClick={onGo} disabled={!first} title={first ? 'Ir a este punto del montaje' : 'Este tramo no está en el montaje'}>
          {first ? formatClock(first[0]) : '—'}
        </button>
        <span className="muted small">{formatDuration(opSeconds(op))}</span>
        <span className={`conf conf-${tone}`} title={`Confianza ${Math.round(op.confidence * 100)} %`}>
          <i style={{ width: `${Math.round(op.confidence * 100)}%` }} />
          <b>{Math.round(op.confidence * 100)}</b>
        </span>
        <span className="spacer" />
        {locked ? (
          <Chip text={STATUS_LABEL[op.status]} tone={op.status === 'applied' ? 'ok' : 'off'} />
        ) : (
          <span className="ai-decide" role="group" aria-label="Decisión">
            <button className={op.status === 'accepted' ? 'on ok' : ''} aria-pressed={op.status === 'accepted'} onClick={() => onDecide(op.status === 'accepted' ? 'proposed' : 'accepted')} title="Aceptar este cambio">
              <Check size={14} aria-hidden />
            </button>
            <button className={op.status === 'rejected' ? 'on bad' : ''} aria-pressed={op.status === 'rejected'} onClick={() => onDecide(op.status === 'rejected' ? 'proposed' : 'rejected')} title="Rechazar este cambio">
              <X size={14} aria-hidden />
            </button>
          </span>
        )}
      </div>
      {(p.text || p.context_before || p.context_after) && (
        <p className="ai-text">
          {p.context_before && <span className="ctx">…{p.context_before.split(' ').slice(-6).join(' ')} </span>}
          {p.text ? <mark>{p.text}</mark> : <mark className="gap">(pausa)</mark>}
          {p.context_after && <span className="ctx"> {p.context_after.split(' ').slice(0, 6).join(' ')}…</span>}
        </p>
      )}
      <p className="muted small">{op.reason}</p>
      {p.notes.map((n) => (
        <p key={n} className="small warn-text">
          {n}
        </p>
      ))}
      {llm && (
        <p className="small ai-llm">
          Modelo de lenguaje: {llm.remove ? 'quitaría' : 'conservaría'} ({Math.round(llm.confidence * 100)} %) — «{llm.reason}»
        </p>
      )}
      {op.depends_on.length > 0 && <p className="muted small">Calculado suponiendo que se aceptan también las muletillas vecinas.</p>}
    </li>
  )
}
