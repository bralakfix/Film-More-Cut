import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Clapperboard, Download, House, LayoutGrid, Redo2, Undo2, X } from 'lucide-react'
import { api, bridge, put } from './api/client'
import { Welcome } from './modules/help/Welcome'
import { Editor } from './modules/editor/Editor'
import { INSPECTOR_LABELS } from './modules/editor/layout'
import { MenuHostCtx } from './modules/editor/menuHost'
import { buildMenus, type EditorCommands } from './modules/editor/menus'
import { ExportDialog } from './modules/export/ExportDialog'
import { HomeScreen } from './modules/home/HomeScreen'
import { NewProjectDialog } from './modules/home/NewProjectDialog'
import type { LocalProject } from './modules/home/projects'
import { AutosaveButton } from './modules/projects/AutosaveButton'
import { ModelsPanel } from './modules/models/ModelsPanel'
import { FailuresPanel } from './modules/settings/FailuresPanel'
import { ModulesPanel } from './modules/settings/ModulesPanel'
import { PluginsPanel } from './modules/settings/PluginsPanel'
import { SystemPanel } from './modules/settings/SystemPanel'
import type { Tool, ToolOpen } from './modules/toolbox/catalog'
import { availabilityFrom, type Availability, type ModelListing } from './modules/toolbox/filter'
import { ToolboxScreen } from './modules/toolbox/ToolboxScreen'
import { ToolSheet } from './modules/toolbox/ToolSheet'
import { ErrorBoundary } from './shared/ErrorBoundary'
import { MenuBar } from './shared/MenuBar'
import { ResourceMeter } from './shared/ResourceMeter'
import { ScreenActiveCtx } from './shared/screen'
import { ProjectProvider, useProject } from './state/project'

const DIAGNOSTICS = [
  { id: 'system', label: 'Sistema y capacidades', view: SystemPanel },
  { id: 'failures', label: 'Fallos y prueba', view: FailuresPanel },
  { id: 'models', label: 'Modelos de IA', view: ModelsPanel },
  { id: 'modules', label: 'Módulos', view: ModulesPanel },
  { id: 'plugins', label: 'Plugins', view: PluginsPanel },
] as const

/** Pantallas principales. El editor sigue montado (oculto) mientras se visitan las otras: no pierde su estado. */
type View = 'home' | 'toolbox' | 'editor'

export function App() {
  return (
    <ProjectProvider>
      <Shell />
    </ProjectProvider>
  )
}

function Shell() {
  const { project, loading, error, setError, closeProject, undo, redo, connected, importMedia, openProject, createProject } = useProject()
  const [diag, setDiag] = useState<(typeof DIAGNOSTICS)[number]['id'] | null>(null)
  const [view, setView] = useState<View>('home')
  const [exporting, setExporting] = useState(false)
  const [editorCommands, setEditorCommands] = useState<EditorCommands | null>(null)
  const [newProject, setNewProject] = useState<string | null>(null) // relación de aspecto elegida
  const [projectsDir, setProjectsDir] = useState<string | null>(null)
  const [sheet, setSheet] = useState<Tool | null>(null)
  const [pending, setPending] = useState<ToolOpen | null>(null) // herramienta que se abrirá al haber proyecto
  const [hint, setHint] = useState<string | null>(null)
  const [availability, setAvailability] = useState<Availability | null>(null)
  const DiagView = DIAGNOSTICS.find((t) => t.id === diag)?.view
  const inEditor = !!project && !diag && view === 'editor'
  // Tutorial de bienvenida (etapa 10): una sola vez, marcado en los ajustes del servicio; se reabre desde «Ayuda».
  const [welcome, setWelcome] = useState(false)
  useEffect(() => {
    api<{ seen: boolean }>('/api/ui/welcome').then((r) => !r.seen && setWelcome(true)).catch(() => undefined)
  }, [])
  const closeWelcome = useCallback(() => {
    setWelcome(false)
    void put('/api/ui/welcome', { seen: true }).catch(() => undefined)
  }, [])

  // Al abrir o crear un proyecto se entra en el editor; al cerrarlo se vuelve al inicio.
  const path = project?.path ?? null
  const lastPath = useRef<string | null>(null)
  useEffect(() => {
    if (path && path !== lastPath.current) setView('editor')
    if (!path) setView((v) => (v === 'editor' ? 'home' : v))
    lastPath.current = path
  }, [path])
  // El aviso de una herramienta se quita al salir del editor o al cambiar de proyecto (no al entrar: lo pone `run`).
  useEffect(() => {
    if (view !== 'editor') setHint(null)
  }, [view])
  useEffect(() => setHint(null), [path])

  // Qué modelos hay instalados (solo el listado: no se carga ningún modelo). Se pide al ir al inicio o a la caja.
  useEffect(() => {
    if (view === 'editor' || diag) return
    api<ModelListing & { models_dir: string }>('/api/models').then((l) => setAvailability(availabilityFrom(l))).catch(() => undefined)
    api<{ projects_dir: string }>('/api/projects').then((r) => setProjectsDir(r.projects_dir)).catch(() => undefined)
  }, [view, diag])

  const run = useCallback(
    (open: ToolOpen, name: string) => {
      const ed = editorCommands
      if (!ed) return
      setSheet(null)
      setView('editor')
      if (open.to === 'inspector') {
        ed.actions.openInspector(open.tab)
        const hasClip = open.clip === 'video' ? ed.hasVideoSelected : ed.selectionSize > 0
        if (open.clip && !hasClip) {
          setHint(`«${name}» está en el inspector, pestaña ${INSPECTOR_LABELS[open.tab]}: selecciona un clip${open.clip === 'video' ? ' de vídeo' : ''} en la línea de tiempo.`)
        }
      } else if (open.to === 'panel') ed.openPanel(open.panel)
      else if (open.to === 'library') ed.actions.openLibrary(open.tab)
      else if (open.to === 'source') {
        ed.actions.openSource()
        setHint(`«${name}» trabaja sobre el medio original: elige un medio en la biblioteca de la izquierda.`)
      } else if (open.to === 'export') setExporting(true)
    },
    [editorCommands],
  )

  const pendingName = useRef('')
  // La herramienta elegida sin proyecto se abre en cuanto el editor está listo con el proyecto nuevo.
  useEffect(() => {
    if (pending && project && editorCommands && view === 'editor') {
      run(pending, pendingName.current)
      setPending(null)
    }
  }, [pending, project, editorCommands, view, run])

  const launch = (tool: Tool) => {
    if (tool.open.to === 'sheet' || !project) setSheet(tool)
    else run(tool.open, tool.name)
  }

  const openLocal = (p: LocalProject) => {
    if (p.is_open) setView('editor')
    else void openProject(p.path).catch(() => undefined) // el error lo muestra el estado del proyecto
  }
  const openOther = () => {
    const b = bridge()
    if (b.pickProject) {
      void b.pickProject().then((p) => {
        if (p) void openProject(p).catch(() => undefined)
      })
      return
    }
    const p = window.prompt('Ruta completa del archivo .vedit')
    if (p?.trim()) void openProject(p.trim()).catch(() => undefined)
  }

  const menus = useMemo(() => {
    const b = bridge()
    const app = inEditor
      ? {
          canUndo: project!.can_undo,
          canRedo: project!.can_redo,
          undo: () => void undo(),
          redo: () => void redo(),
          closeProject: () => void closeProject(),
          exportProject: () => setExporting(true),
          openDiagnostics: () => setDiag('system'),
          importMedia: b.pickMedia
            ? () =>
                void b.pickMedia!().then((paths) => {
                  if (paths.length) void importMedia(paths).catch(() => undefined) // el error lo muestra el estado del proyecto
                })
            : null,
        }
      : null
    const tutorial = { label: 'Tutorial de bienvenida…', onSelect: () => setWelcome(true) }
    return buildMenus(app, inEditor ? editorCommands : null).map((m) =>
      // Fuera del editor solo quedan «Ayuda → Tutorial» y «Ayuda → Diagnóstico».
      m.id !== 'help'
        ? m
        : !app
          ? { ...m, items: [tutorial, { label: 'Diagnóstico…', onSelect: () => setDiag('system') }] }
          : { ...m, items: [tutorial, ...m.items] },
    )
  }, [inEditor, project, editorCommands, undo, redo, closeProject, importMedia])

  const nav = (id: View, label: string, Icon: typeof House, title?: string) => (
    <button className={`nav-btn ${view === id && !diag ? 'on' : ''}`} aria-current={view === id && !diag ? 'page' : undefined}
      onClick={() => {
        setDiag(null)
        setView(id)
      }} title={title ?? label}>
      <Icon size={16} aria-hidden />
      <span>{label}</span>
    </button>
  )

  return (
    <div className="app">
      <header className="topbar">
        <h1>Film-More-Cut</h1>
        <nav className="app-nav" aria-label="Pantallas">
          {nav('home', 'Inicio', House)}
          {nav('toolbox', 'Herramientas', LayoutGrid, 'Caja de herramientas')}
          {project && nav('editor', 'Editor', Clapperboard, `Editor: ${project.document.name}`)}
        </nav>
        {!diag && <MenuBar menus={menus} />}
        {inEditor && (
          <span className="project-name" title={project.path}>
            {project.document.name}
          </span>
        )}
        <span className="spacer" />
        {inEditor && (
          <>
            <AutosaveButton projectPath={project.path} />
            <span className="topbar-sep" aria-hidden />
            <button className="icon-btn" onClick={() => void undo()} disabled={!project.can_undo} title="Deshacer (Ctrl+Z)" aria-label="Deshacer">
              <Undo2 size={16} aria-hidden />
            </button>
            <button className="icon-btn" onClick={() => void redo()} disabled={!project.can_redo} title="Rehacer (Ctrl+Y)" aria-label="Rehacer">
              <Redo2 size={16} aria-hidden />
            </button>
          </>
        )}
        {!connected && <span className="chip warn">Reconectando con el servicio…</span>}
        {diag && <button onClick={() => setDiag(null)}>Volver</button>}
        {inEditor && (
          <button className="primary export-btn" onClick={() => setExporting(true)} title="Exportar el montaje a un archivo de vídeo o audio">
            <Download size={16} aria-hidden />
            Exportar
          </button>
        )}
      </header>

      {exporting && project && (
        <ExportDialog onClose={() => setExporting(false)} playhead={editorCommands?.playhead}
          selectedSpan={editorCommands?.selectedSpan ?? null} />
      )}

      {error && !diag && (
        <div className="banner error top">
          {error}
          <button className="link" onClick={() => setError(null)}>
            Cerrar
          </button>
        </div>
      )}
      {hint && inEditor && (
        <div className="banner top hint" role="status">
          {hint}
          <button className="icon" onClick={() => setHint(null)} aria-label="Cerrar el aviso">
            <X size={14} aria-hidden />
          </button>
        </div>
      )}

      {diag && DiagView && (
        <>
          <nav className="tabs" role="tablist">
            {DIAGNOSTICS.map((t) => (
              <button key={t.id} role="tab" aria-selected={t.id === diag} onClick={() => setDiag(t.id)}>
                {t.label}
              </button>
            ))}
          </nav>
          <main className="content">
            <DiagView />
          </main>
        </>
      )}
      {loading && !diag && <main className="content muted">Conectando…</main>}
      {!loading && !diag && view === 'home' && (
        <main className="screen">
          <ErrorBoundary label="La pantalla de inicio">
            <HomeScreen onNew={setNewProject} onOpen={openLocal} onOpenOther={openOther} onTool={launch} onToolbox={() => setView('toolbox')} />
          </ErrorBoundary>
        </main>
      )}
      {!loading && !diag && view === 'toolbox' && (
        <main className="screen">
          <ErrorBoundary label="La caja de herramientas">
            <ToolboxScreen availability={availability} onOpen={launch} onInfo={setSheet} />
          </ErrorBoundary>
        </main>
      )}
      {project && (
        <ScreenActiveCtx.Provider value={inEditor}>
          <div className="editor-host" hidden={!inEditor}>
            <ErrorBoundary label="El editor">
              <MenuHostCtx.Provider value={setEditorCommands}>
                <Editor />
              </MenuHostCtx.Provider>
            </ErrorBoundary>
          </div>
        </ScreenActiveCtx.Provider>
      )}

      {newProject !== null && (
        <NewProjectDialog
          aspect={newProject}
          projectsDir={projectsDir}
          onCancel={() => {
            setNewProject(null)
            setPending(null)
          }}
          onCreate={async (name, settings) => {
            await createProject(name, settings)
            setNewProject(null)
          }}
        />
      )}
      {sheet && (
        <ToolSheet
          tool={sheet}
          availability={availability}
          hasProject={!!project}
          onClose={() => setSheet(null)}
          onRun={(open) => run(open, sheet.name)}
          onNewProject={() => {
            pendingName.current = sheet.name
            setPending(sheet.open.to === 'sheet' ? (sheet.alternative?.open ?? null) : sheet.open)
            setSheet(null)
            setNewProject('16:9')
          }}
          onGoHome={() => {
            pendingName.current = sheet.name
            setPending(sheet.open.to === 'sheet' ? (sheet.alternative?.open ?? null) : sheet.open)
            setSheet(null)
            setView('home')
          }}
          onModels={() => {
            setSheet(null)
            setDiag('models')
          }}
        />
      )}
      {welcome && <Welcome onClose={closeWelcome} onModels={() => setDiag('models')} />}
      <footer className="statusbar">
        <ResourceMeter />
      </footer>
    </div>
  )
}
