// Pantalla de inicio: crear (con relación de aspecto), continuar, accesos rápidos y proyectos locales.
import { useMemo, useRef, useState } from 'react'
import { ArrowRight, ChevronDown, ChevronRight, Plus } from 'lucide-react'
import { ContextMenu } from '../../shared/ContextMenu'
import { useApi } from '../../shared/useApi'
import { FEATURED, STATUS_LABEL, type Tool } from '../toolbox/catalog'
import { ASPECTS, DEFAULT_FPS, QUICK_ASPECTS, aspectById, fpsLabel } from './aspect'
import { LocalProjects } from './LocalProjects'
import { formatDuration, relativeDate, sortProjects, type LocalProject } from './projects'

const FRAME_W = 150
const FRAME_H = 110

/** Marco de la proporción elegida dentro de una caja de 150×110 (cambia de forma con una transición). */
const frameSize = (ratio: number) =>
  ratio >= FRAME_W / FRAME_H ? { width: FRAME_W, height: Math.round(FRAME_W / ratio) } : { width: Math.round(FRAME_H * ratio), height: FRAME_H }

export function HomeScreen({ onNew, onOpen, onOpenOther, onTool, onToolbox }: {
  onNew: (aspect: string) => void
  onOpen: (p: LocalProject) => void
  onOpenOther: () => void
  onTool: (t: Tool) => void
  onToolbox: () => void
}) {
  const [aspect, setAspect] = useState('16:9')
  const [moreMenu, setMoreMenu] = useState<{ x: number; y: number } | null>(null)
  const moreBtn = useRef<HTMLButtonElement>(null)
  const list = useApi<{ projects: LocalProject[]; projects_dir: string }>('/api/projects/local')
  const projects = list.data?.projects ?? null
  const preset = aspectById(aspect) ?? ASPECTS[0]
  const [w, h] = preset.sizes[0]
  const extra = !QUICK_ASPECTS.includes(aspect)

  // «Continuar»: el proyecto abierto, o el último abierto que se pueda abrir.
  const resume = useMemo(() => {
    const ok = (projects ?? []).filter((p) => p.state === 'ok' || p.state === 'missing_media')
    return ok.find((p) => p.is_open) ?? sortProjects(ok.filter((p) => p.opened_at), 'opened')[0] ?? null
  }, [projects])

  return (
    <div className="home-screen">
      <div className="home-aspects" role="radiogroup" aria-label="Relación de aspecto del nuevo proyecto">
        <span className="muted small">Relación de aspecto</span>
        {QUICK_ASPECTS.map((id) => (
          <button key={id} role="radio" aria-checked={aspect === id} className={`aspect-chip ${aspect === id ? 'on' : ''}`}
            onClick={() => setAspect(id)} title={aspectById(id)?.hint} aria-label={`${id} · ${aspectById(id)?.hint}`}>
            <span className="aspect-shape" style={{ aspectRatio: id.replace(':', ' / ') }} aria-hidden />
            {id}
          </button>
        ))}
        <button ref={moreBtn} className={`aspect-chip ${extra ? 'on' : ''}`} aria-haspopup="menu" aria-checked={extra} role="radio"
          aria-label={extra ? `${aspect} · ${preset.hint} (más relaciones)` : 'Más relaciones de aspecto'}
          onClick={() => {
            const r = moreBtn.current?.getBoundingClientRect()
            if (r) setMoreMenu({ x: r.left, y: r.bottom + 4 })
          }}>
          {extra ? aspect : 'Más'}
          <ChevronDown size={13} aria-hidden />
        </button>
        {moreMenu && (
          <ContextMenu
            x={moreMenu.x}
            y={moreMenu.y}
            onClose={() => setMoreMenu(null)}
            items={[
              ...ASPECTS.filter((a) => !QUICK_ASPECTS.includes(a.id)).map((a) => ({
                label: `${a.id} · ${a.hint}`, checked: aspect === a.id, onSelect: () => setAspect(a.id),
              })),
              'separator' as const,
              { label: 'Personalizada…', onSelect: () => onNew('custom') },
            ]}
          />
        )}
      </div>

      <div className="home-hero">
        <button className="hero-new" onClick={() => onNew(aspect)}>
          <span className="hero-text">
            <span className="hero-plus" aria-hidden>
              <Plus size={22} />
            </span>
            <strong>Nuevo proyecto</strong>
            <span className="hero-sub">
              {aspect} · {preset.hint} · {w}×{h} · {fpsLabel(DEFAULT_FPS)}
            </span>
          </span>
          <span className="hero-frame-box" aria-hidden>
            <span className="hero-frame" style={frameSize(preset.ratio[0] / preset.ratio[1])} />
          </span>
        </button>
        <section className="hero-resume" aria-label="Continuar">
          <span className="muted small">{resume?.is_open ? 'Proyecto abierto' : 'Continuar donde lo dejaste'}</span>
          {resume ? (
            <button className="resume-btn" onClick={() => onOpen(resume)} title={resume.path}>
              <strong>{resume.name}</strong>
              <span className="muted small">
                {[resume.width && resume.height ? `${resume.width}×${resume.height}` : null,
                  resume.clip_count ? formatDuration(resume.duration_s) : 'vacío',
                  relativeDate(resume.opened_at ?? resume.modified_at, Date.now())].filter(Boolean).join(' · ')}
              </span>
              <span className="resume-go">
                {resume.is_open ? 'Volver al editor' : 'Abrir'}
                <ArrowRight size={15} aria-hidden />
              </span>
            </button>
          ) : (
            <p className="muted small">{projects ? 'Todavía no has abierto ningún proyecto.' : 'Leyendo…'}</p>
          )}
        </section>
      </div>

      <section className="quick-tools" aria-label="Accesos rápidos">
        <ul>
          {FEATURED.map((t) => (
            <li key={t.id}>
              <button className="quick-tool" onClick={() => onTool(t)} title={`${t.name}\n${t.description}\nEstado: ${STATUS_LABEL[t.status]}`}>
                <span className={`quick-icon cat-${t.category}`} aria-hidden>
                  <t.icon size={20} />
                </span>
                <span className="quick-name">{t.name}</span>
                <span className={`status-dot st-${t.status}`} aria-label={STATUS_LABEL[t.status]} />
              </button>
            </li>
          ))}
          <li>
            <button className="quick-tool more" onClick={onToolbox}>
              <span className="quick-icon" aria-hidden>
                <ChevronRight size={20} />
              </span>
              <span className="quick-name">Todas las herramientas</span>
            </button>
          </li>
        </ul>
      </section>

      <LocalProjects
        projects={projects}
        projectsDir={list.data?.projects_dir ?? null}
        loading={list.loading}
        error={list.error}
        onReload={() => void list.reload()}
        onOpen={onOpen}
        onOpenOther={onOpenOther}
        onNew={() => onNew(aspect)}
      />
    </div>
  )
}
