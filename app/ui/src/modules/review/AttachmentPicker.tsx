// «Imagen…», «Sticker…» y «Dónde» al escribir un comentario (etapa 11 del plan A–H). La imagen se IMPORTA al proyecto
// con el flujo normal de importación (queda en Medios) y el comentario la guarda por su id.

import { useEffect, useState } from 'react'
import { ImagePlus, Sticker, X } from 'lucide-react'
import { api, bridge } from '../../api/client'
import { useProject } from '../../state/project'
import {
  attachmentLabel, fileName, isImagePath, type AttachmentPosition, type CommentAttachment, type StickerCatalog,
} from './attachments'

let catalogCache: StickerCatalog | null = null

export function useStickerCatalog(): StickerCatalog | null {
  const [catalog, setCatalog] = useState<StickerCatalog | null>(catalogCache)
  useEffect(() => {
    if (catalogCache) return
    api<StickerCatalog>('/api/feedback/stickers')
      .then((c) => {
        catalogCache = c
        setCatalog(c)
      })
      .catch(() => undefined)
  }, [])
  return catalog
}

export function AttachmentPicker({ value, onChange }: { value: CommentAttachment | null; onChange: (a: CommentAttachment | null) => void }) {
  const { media, importMedia, setError } = useProject()
  const catalog = useStickerCatalog()
  const [open, setOpen] = useState<'sticker' | 'image' | null>(null)
  const [busy, setBusy] = useState(false)
  const b = bridge()
  const images = media.filter((m) => m.kind === 'image')

  const importImage = async () => {
    if (!b.pickMedia) return
    const paths = (await b.pickMedia()).filter(isImagePath)
    if (!paths.length) return
    setBusy(true)
    try {
      const res = await importMedia(paths.slice(0, 1))
      const item = res.imported.find((m) => m.kind === 'image')
      if (item) {
        onChange({ kind: 'image', media_id: item.id, position: value?.position })
        setOpen(null)
      } else {
        setError(res.errors[0] ? `No se pudo importar «${fileName(paths[0])}».` : 'Ese archivo no es una imagen.')
      }
    } catch {
      /* el error lo muestra el estado del proyecto */
    } finally {
      setBusy(false)
    }
  }

  const setPosition = (p: string) => {
    if (!value) return
    const next = { ...value } as CommentAttachment
    if (p) next.position = p as AttachmentPosition
    else delete next.position
    onChange(next)
  }

  const sticker = value?.kind === 'sticker' ? catalog?.stickers.find((s) => s.template === value.template) : undefined
  const fixed = sticker && !sticker.positionable

  return (
    <div className="attach" data-testid="comment-attach">
      <div className="row wrap">
        <button className="btn-icon" aria-expanded={open === 'image'} onClick={() => setOpen(open === 'image' ? null : 'image')} disabled={busy}>
          <ImagePlus size={14} aria-hidden /> Imagen…
        </button>
        <button className="btn-icon" aria-expanded={open === 'sticker'} onClick={() => setOpen(open === 'sticker' ? null : 'sticker')}>
          <Sticker size={14} aria-hidden /> Sticker…
        </button>
        {value && (
          <select value={value.position ?? ''} onChange={(e) => setPosition(e.target.value)} aria-label="Dónde poner el adjunto"
            disabled={fixed} title={fixed ? 'Este sticker tiene un sitio fijo' : ''}>
            <option value="">Dónde: según el texto (centro)</option>
            {catalog?.positions.map((p) => (
              <option key={p.key} value={p.key}>
                {p.label[0].toUpperCase() + p.label.slice(1)}
              </option>
            ))}
          </select>
        )}
      </div>
      {value && (
        <div className="attach-chip small" role="status">
          <span>{attachmentLabel(value, media, catalog)}</span>
          <button className="icon" aria-label="Quitar el adjunto" title="Quitar" onClick={() => onChange(null)}>
            <X size={12} aria-hidden />
          </button>
        </div>
      )}
      {open === 'image' && (
        <div className="attach-pop">
          {b.pickMedia && (
            <button className="primary" onClick={() => void importImage()} disabled={busy}>
              {busy ? 'Importando…' : 'Importar una imagen del equipo…'}
            </button>
          )}
          {images.length > 0 ? (
            <>
              <p className="muted small">O una imagen que ya está en el proyecto:</p>
              <ul className="attach-list">
                {images.map((m) => (
                  <li key={m.id}>
                    <button className={value?.kind === 'image' && value.media_id === m.id ? 'selected' : ''}
                      onClick={() => { onChange({ kind: 'image', media_id: m.id, position: value?.position }); setOpen(null) }}>
                      {fileName(m.path)}
                    </button>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            !b.pickMedia && <p className="muted small">Importa primero la imagen en «Medios» (PNG, JPG, WebP, GIF…).</p>
          )}
        </div>
      )}
      {open === 'sticker' && (
        <div className="attach-pop">
          <ul className="attach-grid">
            {catalog?.stickers.map((s) => (
              <li key={s.key}>
                <button className={value?.kind === 'sticker' && value.template === s.template ? 'selected' : ''}
                  onClick={() => { onChange({ kind: 'sticker', template: s.template, position: s.positionable ? value?.position : undefined }); setOpen(null) }}>
                  {s.label}
                </button>
              </li>
            ))}
          </ul>
          {!catalog && <p className="muted small">Cargando stickers…</p>}
        </div>
      )}
    </div>
  )
}
