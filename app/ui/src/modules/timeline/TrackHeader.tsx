import { useEffect, useRef, useState } from 'react'
import {
  AudioLines, Captions, Eye, EyeOff, Film, Headphones, Lock, LockOpen, Mic, Music, Shapes, Volume2, VolumeX, type LucideIcon,
} from 'lucide-react'
import type { Track } from '../../api/types'
import { useProject } from '../../state/project'

const KIND_ICON: Record<string, LucideIcon> = { video: Film, audio: AudioLines, music: Music, voice: Mic, caption: Captions, graphics: Shapes }

export function TrackHeader({ track, selected, onSelect }: { track: Track; selected: boolean; onSelect: () => void }) {
  const { edit } = useProject()
  const [renaming, setRenaming] = useState(false)
  const [draft, setDraft] = useState(track.name ?? '')
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (renaming) input.current?.select()
  }, [renaming])

  const toggle = (key: 'muted' | 'solo' | 'locked' | 'hidden') => (e: React.MouseEvent) => {
    e.stopPropagation()
    void edit({ op: 'track.update', track_id: track.id, [key]: !track[key] })
  }

  const commitName = () => {
    setRenaming(false)
    const name = draft.trim()
    if (name && name !== track.name) void edit({ op: 'track.update', track_id: track.id, name })
    else setDraft(track.name ?? '')
  }

  const Kind = KIND_ICON[track.kind] ?? Film
  return (
    <div className={`tl-header ${selected ? 'selected' : ''}`} onClick={onSelect}>
      <div className="tl-name" onDoubleClick={() => setRenaming(true)} title="Doble clic para renombrar">
        <span className="tl-kind" aria-hidden>
          <Kind size={14} />
        </span>
        {renaming ? (
          <input
            ref={input}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commitName}
            onKeyDown={(e) => {
              if (e.key === 'Enter') commitName()
              if (e.key === 'Escape') {
                setDraft(track.name ?? '')
                setRenaming(false)
              }
              e.stopPropagation()
            }}
            aria-label="Nombre de la pista"
          />
        ) : (
          <span className="tl-title">{track.name}</span>
        )}
      </div>
      <div className="tl-btns">
        <button className={track.locked ? 'on' : ''} onClick={toggle('locked')} title={track.locked ? 'Desbloquear pista' : 'Bloquear pista'}
          aria-label="Bloquear pista" aria-pressed={!!track.locked}>
          {track.locked ? <Lock size={14} aria-hidden /> : <LockOpen size={14} aria-hidden />}
        </button>
        <button className={track.muted ? 'on' : ''} onClick={toggle('muted')} title={track.muted ? 'Activar el sonido de la pista' : 'Silenciar pista'}
          aria-label="Silenciar pista" aria-pressed={!!track.muted}>
          {track.muted ? <VolumeX size={14} aria-hidden /> : <Volume2 size={14} aria-hidden />}
        </button>
        <button className={track.solo ? 'on' : ''} onClick={toggle('solo')} title="Solo (silencia las demás)" aria-label="Solo" aria-pressed={!!track.solo}>
          <Headphones size={14} aria-hidden />
        </button>
        {(track.kind === 'video' || track.kind === 'graphics') && (
          <button className={track.hidden ? 'on' : ''} onClick={toggle('hidden')} title={track.hidden ? 'Mostrar la imagen de la pista' : 'Ocultar la imagen de la pista'}
            aria-label="Ocultar imagen de la pista" aria-pressed={!!track.hidden}>
            {track.hidden ? <EyeOff size={14} aria-hidden /> : <Eye size={14} aria-hidden />}
          </button>
        )}
      </div>
    </div>
  )
}
