import { useState, type DragEvent } from 'react'
import { FolderPlus, Search, Star } from 'lucide-react'
import type { MediaItem } from '../../api/types'
import { useProject } from '../../state/project'
import { MEDIA_MIME } from '../editor/EditorContext'
import { type LibraryView, counts, parseTags } from './organize'

const same = (a: LibraryView, b: LibraryView) => (typeof a === 'string' || typeof b === 'string' ? a === b : a.folder === b.folder)

/** Buscador y pestañas de la biblioteca: todos, favoritos, sin carpeta y cada carpeta (soltar un medio en una carpeta lo
 * mueve allí). Con una carpeta elegida, se puede renombrar o borrar (sus medios se quedan, sin carpeta). */
export function LibraryFilters({ media, folders, view, setView, query, setQuery }: {
  media: MediaItem[]; folders: string[]; view: LibraryView; setView: (v: LibraryView) => void; query: string; setQuery: (q: string) => void
}) {
  const { edit } = useProject()
  const [naming, setNaming] = useState<{ mode: 'new' | 'rename'; text: string } | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [over, setOver] = useState<string | null>(null)
  const n = counts(media, folders)
  const folder = typeof view === 'object' ? view.folder : null

  const dropOn = (name: string) => ({
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes(MEDIA_MIME)) return
      e.preventDefault()
      e.stopPropagation()
      setOver(name)
    },
    onDragLeave: () => setOver(null),
    onDrop: (e: DragEvent) => {
      const id = e.dataTransfer.getData(MEDIA_MIME)
      setOver(null)
      if (!id) return
      e.preventDefault()
      e.stopPropagation() // no es una importación de archivos
      void edit({ op: 'media.organize', media_ids: [id], folder: name })
    },
  })

  const submitName = async () => {
    if (!naming) return
    const text = naming.text.trim()
    if (!text) return setNaming(null)
    const ok = naming.mode === 'new'
      ? await edit({ op: 'media.folder.add', name: text })
      : await edit({ op: 'media.folder.rename', name: folder, new_name: text })
    if (ok) {
      setView({ folder: text })
      setNaming(null)
    }
  }

  const tab = (v: LibraryView, label: React.ReactNode, count: number, title?: string, drop?: string) => (
    <button key={typeof v === 'string' ? v : `f:${v.folder}`} className={`lib-tab${same(view, v) ? ' on' : ''}${drop && over === drop ? ' drop' : ''}`}
      aria-pressed={same(view, v)} title={title} onClick={() => { setView(v); setConfirmDelete(false) }} {...(drop ? dropOn(drop) : {})}>
      {label} <span className="muted">{count}</span>
    </button>
  )

  return (
    <div className="lib-filters">
      <label className="lib-search">
        <Search size={14} aria-hidden />
        <input type="search" placeholder="Buscar por nombre, carpeta o etiqueta" value={query} onChange={(e) => setQuery(e.target.value)}
          aria-label="Buscar en la biblioteca" />
      </label>
      <div className="lib-tabs" role="group" aria-label="Carpetas de la biblioteca">
        {tab('all', 'Todos', n.all)}
        {tab('fav', <><Star size={12} aria-hidden /> Favoritos</>, n.fav)}
        {tab('none', 'Sin carpeta', n.none)}
        {folders.map((f) => tab({ folder: f }, f, n.folders[f] ?? 0, 'Suelta aquí un medio para moverlo a esta carpeta', f))}
        <button className="lib-tab" title="Nueva carpeta" aria-label="Nueva carpeta" onClick={() => setNaming({ mode: 'new', text: '' })}>
          <FolderPlus size={14} aria-hidden />
        </button>
      </div>
      {naming && (
        <form className="row small" onSubmit={(e) => { e.preventDefault(); void submitName() }}>
          <input autoFocus maxLength={60} placeholder={naming.mode === 'new' ? 'Nombre de la carpeta nueva' : 'Nombre nuevo'} value={naming.text}
            onChange={(e) => setNaming({ ...naming, text: e.target.value })} onKeyDown={(e) => e.key === 'Escape' && setNaming(null)}
            aria-label={naming.mode === 'new' ? 'Nombre de la carpeta nueva' : 'Nombre nuevo de la carpeta'} />
          <button type="submit" disabled={!naming.text.trim()}>{naming.mode === 'new' ? 'Crear' : 'Renombrar'}</button>
          <button type="button" onClick={() => setNaming(null)}>Cancelar</button>
        </form>
      )}
      {folder && !naming && (
        <div className="row small">
          <button className="link" onClick={() => setNaming({ mode: 'rename', text: folder })}>Renombrar carpeta</button>
          {confirmDelete ? (
            <>
              <span className="muted">Sus medios se quedan en la biblioteca.</span>
              <button className="link" onClick={() => void edit({ op: 'media.folder.delete', name: folder }).then((r) => r && setView('all'))}>
                Borrar «{folder}»
              </button>
              <button className="link" onClick={() => setConfirmDelete(false)}>No</button>
            </>
          ) : (
            <button className="link" onClick={() => setConfirmDelete(true)}>Borrar carpeta</button>
          )}
        </div>
      )}
    </div>
  )
}

/** Carpeta y etiquetas del medio elegido. */
export function OrganizeBar({ item, folders }: { item: MediaItem; folders: string[] }) {
  const { edit } = useProject()
  const [tags, setTags] = useState('')
  const organize = (extra: Record<string, unknown>) => edit({ op: 'media.organize', media_ids: [item.id], ...extra })
  return (
    <div className="lib-organize" aria-label="Organizar el medio elegido">
      <label className="select-field">
        Carpeta
        <select value={item.folder ?? ''} onChange={(e) => void organize({ folder: e.target.value || null })}>
          <option value="">Sin carpeta</option>
          {folders.map((f) => (
            <option key={f} value={f}>{f}</option>
          ))}
        </select>
      </label>
      <form className="row small" onSubmit={(e) => {
        e.preventDefault()
        const add = parseTags(tags)
        if (add.length) void organize({ add_tags: add }).then((r) => r && setTags(''))
      }}>
        <input placeholder="Etiquetas, separadas por comas" value={tags} onChange={(e) => setTags(e.target.value)} aria-label="Añadir etiquetas" />
        <button type="submit" disabled={!parseTags(tags).length}>Añadir</button>
      </form>
      {!!item.tags?.length && (
        <div className="row small wrap">
          {item.tags.map((t) => (
            <span key={t} className="lib-tag">
              {t}
              <button className="link" aria-label={`Quitar la etiqueta ${t}`} onClick={() => void organize({ remove_tags: [t] })}>×</button>
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
