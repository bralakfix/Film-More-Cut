import { useState, type DragEvent } from 'react'
import { Film, Image, Music, Star, X } from 'lucide-react'
import { ApiError, bridge, mediaUrl, post } from '../../api/client'
import type { ImportResult, MediaItem } from '../../api/types'
import { Chip } from '../../shared/Chip'
import { derivedSummary, describe, durationLabel, fileName } from '../../shared/media'
import { useProject } from '../../state/project'
import { MEDIA_MIME, useEditor } from '../editor/EditorContext'
import { LibraryFilters, OrganizeBar } from './LibraryOrganizer'
import { type LibraryView, visibleMedia } from './organize'

interface Props {
  selected: string | null
  onSelect: (id: string) => void
  onOpenSource?: () => void
  /** Solo estos tipos de medio (la pestaña «Audio» de la biblioteca enseña solo el sonido). */
  kinds?: MediaItem['kind'][]
  /** Aviso bajo el título. */
  note?: string
}

interface RelocateResult {
  relinked: string[]
  not_found: string[]
  searched_files: number
}

/** Relocalizar medios que ya no están donde se importaron: buscar en una carpeta o elegir el archivo de uno. */
function useRelocate() {
  const { refresh, setError } = useProject()
  const [notice, setNotice] = useState<string | null>(null)
  // Archivo distinto del original (otra huella y otra forma): se pide confirmación antes de sustituirlo.
  const [pending, setPending] = useState<{ mediaId: string; path: string; message: string } | null>(null)

  const relocate = async (folder: string) => {
    if (!folder.trim()) return
    try {
      const r = await post<RelocateResult>('/api/project/media/relocate', { folder: folder.trim() })
      const missing = r.not_found.length ? ` No se encontraron: ${r.not_found.join(', ')}.` : ''
      const n = r.relinked.length
      const done = n === 0 ? 'No se relocalizó ningún medio' : n === 1 ? 'Relocalizado 1 medio' : `Relocalizados ${n} medios`
      setNotice(`${done} (${r.searched_files} archivo${r.searched_files === 1 ? '' : 's'} revisado${r.searched_files === 1 ? '' : 's'}).${missing}`)
      await refresh()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const relink = async (mediaId: string, path: string, allowDifferent = false) => {
    if (!path.trim()) return
    setPending(null)
    try {
      const r = await post<{ same_file: boolean }>(`/api/project/media/${mediaId}/relink`, { path: path.trim(), allow_different: allowDifferent })
      setNotice(r.same_file ? `Relocalizado: ${fileName(path)}.` : `Sustituido por ${fileName(path)}.`)
      await refresh()
    } catch (e) {
      if (e instanceof ApiError && e.code === 'media.relink_mismatch') setPending({ mediaId, path: path.trim(), message: e.message })
      else setError(e instanceof Error ? e.message : String(e))
    }
  }
  return { notice, setNotice, pending, setPending, relocate, relink }
}

export function MediaLibrary({ selected, onSelect, onOpenSource, kinds, note }: Props) {
  const { media, importMedia, removeMedia, retryMedia, project, edit } = useProject()
  const ed = useEditor()
  const folders = (project?.document as { media_folders?: string[] } | undefined)?.media_folders ?? []
  const [view, setView] = useState<LibraryView>('all')
  const [query, setQuery] = useState('')
  const shown = visibleMedia(media, typeof view === 'object' && !folders.includes(view.folder) ? 'all' : view, query)
    .filter((m) => !kinds || kinds.includes(m.kind))
  const active = media.find((m) => m.id === selected)
  const [report, setReport] = useState<ImportResult | null>(null)
  const [manualPath, setManualPath] = useState('')
  const [folderPath, setFolderPath] = useState('')
  const [dragging, setDragging] = useState(false)
  const b = bridge()
  const rel = useRelocate()
  const offline = media.filter((m) => !m.online)

  const doImport = async (paths: string[]) => {
    if (!paths.length) return
    try {
      const result = await importMedia(paths)
      setReport(result.errors.length || result.skipped.length ? result : null)
      if (result.imported[0]) onSelect(result.imported[0].id)
    } catch {
      /* el error se muestra desde el store */
    }
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDragging(false)
    const files = Array.from(e.dataTransfer.files)
    const paths = b.pathForFile ? files.map((f) => b.pathForFile!(f)).filter(Boolean) : []
    void doImport(paths)
  }

  return (
    <aside
      className={`library ${dragging ? 'dragging' : ''}`}
      onDragOver={(e) => {
        e.preventDefault()
        setDragging(true)
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
    >
      <div className="panel-head">
        <h2>{kinds?.length === 1 && kinds[0] === 'audio' ? 'Audio' : 'Medios'}</h2>
        {b.pickMedia && (
          <button className="primary" onClick={() => void b.pickMedia!().then(doImport)}>
            Importar…
          </button>
        )}
      </div>
      {note && <p className="muted small">{note}</p>}
      {!b.pickMedia && (
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault()
            void doImport([manualPath.trim()]).then(() => setManualPath(''))
          }}
        >
          <input
            placeholder="Ruta completa del archivo"
            value={manualPath}
            onChange={(e) => setManualPath(e.target.value)}
            aria-label="Ruta del medio a importar"
          />
          <button type="submit" disabled={!manualPath.trim()}>
            Importar
          </button>
        </form>
      )}

      {report && (
        <div className="banner error small">
          {report.errors.map((e) => (
            <div key={e.path}>
              <strong>{fileName(e.path)}:</strong> {e.user_message}
            </div>
          ))}
          {report.skipped.map((s) => (
            <div key={s.path}>
              <strong>{fileName(s.path)}:</strong> {s.reason}
            </div>
          ))}
          <button className="link" onClick={() => setReport(null)}>
            Cerrar
          </button>
        </div>
      )}

      {offline.length > 0 && (
        <div className="banner warn small relocate">
          <div>
            {offline.length === 1 ? 'Falta 1 medio' : `Faltan ${offline.length} medios`}: se movieron, se renombraron o la unidad no está conectada.
          </div>
          {b.pickFolder ? (
            <button onClick={() => void b.pickFolder!().then((f) => (f ? rel.relocate(f) : undefined))}>Buscar en una carpeta…</button>
          ) : (
            <form
              className="row"
              onSubmit={(e) => {
                e.preventDefault()
                void rel.relocate(folderPath)
              }}
            >
              <input placeholder="Carpeta donde buscar" value={folderPath} onChange={(e) => setFolderPath(e.target.value)} aria-label="Carpeta donde buscar los medios" />
              <button type="submit" disabled={!folderPath.trim()}>
                Buscar
              </button>
            </form>
          )}
        </div>
      )}
      {rel.notice && (
        <div className="banner small">
          {rel.notice}{' '}
          <button className="link" onClick={() => rel.setNotice(null)}>
            Cerrar
          </button>
        </div>
      )}
      {rel.pending && (
        <div className="banner warn small">
          {rel.pending.message}
          <div className="row">
            <button onClick={() => void rel.relink(rel.pending!.mediaId, rel.pending!.path, true)}>Usar este archivo de todos modos</button>
            <button onClick={() => rel.setPending(null)}>Cancelar</button>
          </div>
        </div>
      )}

      {media.length === 0 ? (
        <p className="muted empty">
          Arrastra aquí videos, audio o imágenes{b.pickMedia ? ' o usa «Importar…»' : ''}. Los originales nunca se
          modifican.
        </p>
      ) : (
        <>
        <LibraryFilters media={media} folders={folders} view={view} setView={setView} query={query} setQuery={setQuery} />
        {shown.length === 0 && <p className="muted small empty">No hay medios {query.trim() ? 'que coincidan con la búsqueda' : 'aquí'}.</p>}
        <ul className="media-list">
          {shown.map((m) => (
            <MediaRow
              key={m.id}
              item={m}
              active={m.id === selected}
              onSelect={() => onSelect(m.id)}
              onOpen={() => {
                onSelect(m.id)
                onOpenSource?.()
              }}
              onAdd={() => ed.actions.addMedia(m.id)}
              onRemove={() => void removeMedia(m.id)}
              onRetry={() => void retryMedia(m.id)}
              onRelink={(path) => void rel.relink(m.id, path)}
              onFavorite={() => void edit({ op: 'media.organize', media_ids: [m.id], favorite: !m.favorite })}
            />
          ))}
        </ul>
        {active && <OrganizeBar item={active} folders={folders} />}
        </>
      )}
    </aside>
  )
}

function MediaRow({ item, active, onSelect, onOpen, onAdd, onRemove, onRetry, onRelink, onFavorite }: {
  item: MediaItem
  active: boolean
  onSelect: () => void
  onOpen: () => void
  onAdd: () => void
  onRemove: () => void
  onRetry: () => void
  onRelink: (path: string) => void
  onFavorite: () => void
}) {
  const summary = derivedSummary(item)
  const thumbsReady = item.derived.thumbs?.state === 'ready'
  const b = bridge()
  const [typing, setTyping] = useState<string | null>(null)
  return (
    <li
      className={`media-row ${active ? 'active' : ''}`}
      onClick={onSelect}
      onDoubleClick={onOpen}
      draggable
      onDragStart={(e) => {
        e.dataTransfer.setData(MEDIA_MIME, item.id)
        e.dataTransfer.effectAllowed = 'copy'
      }}
      title="Arrastra a la línea de tiempo · doble clic para ver el original"
    >
      <div className="thumb">
        {thumbsReady ? (
          <div
            className="thumb-img"
            style={{
              backgroundImage: `url("${mediaUrl(item.id, 'thumbs')}")`,
              // Tira de 10 miniaturas para video (se muestra la primera); 1 para imágenes.
              backgroundSize: item.kind === 'video' ? '1000% 100%' : 'cover',
            }}
          />
        ) : (
          <span className="thumb-kind" aria-hidden>
            {item.kind === 'audio' ? <Music size={20} /> : item.kind === 'image' ? <Image size={20} /> : <Film size={20} />}
          </span>
        )}
        <span className="badge">{durationLabel(item)}</span>
      </div>
      <div className="meta">
        <div className="name" title={item.path}>
          {fileName(item.path)}
        </div>
        <div className="muted small">{describe(item.probe)}</div>
        {(item.folder || !!item.tags?.length) && (
          <div className="lib-meta small">
            {item.folder && <span className="muted">{item.folder}</span>}
            {item.tags?.map((t) => (
              <span key={t} className="lib-tag">{t}</span>
            ))}
          </div>
        )}
        {summary && (
          <div className="row small">
            <Chip text={summary.text} tone={summary.tone} />
            {summary.tone === 'bad' && item.online && (
              <button
                className="link"
                onClick={(e) => {
                  e.stopPropagation()
                  onRetry()
                }}
              >
                Reintentar
              </button>
            )}
          </div>
        )}
        {!item.online && (
          <div className="row small" onClick={(e) => e.stopPropagation()}>
            {typing === null ? (
              <button
                className="link"
                title="Elegir dónde está ahora este archivo"
                onClick={() => {
                  if (b.pickMedia) void b.pickMedia().then((paths) => paths[0] && onRelink(paths[0]))
                  else setTyping('')
                }}
              >
                Relocalizar…
              </button>
            ) : (
              <form
                className="row"
                onSubmit={(e) => {
                  e.preventDefault()
                  onRelink(typing)
                  setTyping(null)
                }}
              >
                <input autoFocus placeholder="Nueva ruta del archivo" value={typing} onChange={(e) => setTyping(e.target.value)} aria-label={`Nueva ruta de ${fileName(item.path)}`} />
                <button type="submit" disabled={!typing.trim()}>
                  Usar
                </button>
              </form>
            )}
          </div>
        )}
      </div>
      <div className="row-actions">
        <button
          className={`icon fav${item.favorite ? ' on' : ''}`}
          title={item.favorite ? 'Quitar de favoritos' : 'Marcar como favorito'}
          aria-label={`${item.favorite ? 'Quitar de favoritos' : 'Marcar como favorito'}: ${fileName(item.path)}`}
          aria-pressed={!!item.favorite}
          onClick={(e) => {
            e.stopPropagation()
            onFavorite()
          }}
        >
          <Star size={14} aria-hidden fill={item.favorite ? 'currentColor' : 'none'} />
        </button>
        <button
          className="icon add"
          title="Añadir a la línea de tiempo en el cabezal"
          aria-label={`Añadir ${fileName(item.path)} a la línea de tiempo`}
          onClick={(e) => {
            e.stopPropagation()
            onAdd()
          }}
        >
          ＋
        </button>
        <button
          className="icon"
          title="Quitar del proyecto (el archivo original no se borra)"
          aria-label={`Quitar ${fileName(item.path)}`}
          onClick={(e) => {
            e.stopPropagation()
            onRemove()
          }}
        >
          <X size={14} aria-hidden />
        </button>
      </div>
    </li>
  )
}
