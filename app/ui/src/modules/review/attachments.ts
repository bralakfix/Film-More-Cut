// Adjuntos de un comentario (etapa 11 del plan A–H): una imagen IMPORTADA al proyecto o un sticker incluido, con una
// posición opcional. Interpretar el comentario propone ponerlo como gráfico en su tramo (aplicar y deshacer como siempre).

import type { CommentItem, MediaItem } from '../../api/types'

export type AttachmentPosition =
  | 'top_left' | 'top' | 'top_right' | 'left' | 'center' | 'right' | 'bottom_left' | 'bottom' | 'bottom_right'

export type CommentAttachment =
  | { kind: 'image'; media_id: string; position?: AttachmentPosition }
  | { kind: 'sticker'; template: string; position?: AttachmentPosition }

export interface StickerInfo {
  key: string
  template: string
  label: string
  positionable: boolean
}

export interface StickerCatalog {
  stickers: StickerInfo[]
  positions: { key: AttachmentPosition; label: string }[]
}

export type CommentWithAttachment = CommentItem & { attachment?: CommentAttachment }

/** Extensiones de imagen que la importación acepta (las mismas que el diálogo de Electron). */
export const IMAGE_EXTENSIONS = ['png', 'jpg', 'jpeg', 'webp', 'bmp', 'tif', 'tiff', 'gif']

export function isImagePath(path: string): boolean {
  const ext = path.split('.').pop()?.toLowerCase() ?? ''
  return IMAGE_EXTENSIONS.includes(ext)
}

export function fileName(path: string): string {
  return path.split(/[\\/]/).pop() || path
}

/** Texto corto del adjunto para la lista y la línea de tiempo. */
export function attachmentLabel(a: CommentAttachment, media: MediaItem[], catalog: StickerCatalog | null): string {
  const where = a.position ? catalog?.positions.find((p) => p.key === a.position)?.label : undefined
  let what: string
  if (a.kind === 'image') {
    const m = media.find((x) => x.id === a.media_id)
    what = m ? `Imagen: ${fileName(m.path)}` : 'Imagen que ya no está en el proyecto'
  } else {
    const s = catalog?.stickers.find((x) => x.template === a.template)
    what = `Sticker: ${s?.label ?? a.template.replace('builtin.graphics.', '')}`
  }
  return where ? `${what} · ${where}` : what
}

/** Cuerpo del POST de un comentario nuevo: con adjunto, el texto puede ir vacío (el servicio pone uno descriptivo). */
export function commentBody(text: string, type: string, time: number, attachment: CommentAttachment | null): Record<string, unknown> {
  const body: Record<string, unknown> = { text: text.trim(), type, time }
  if (attachment) body.attachment = attachment
  return body
}

export function canAdd(text: string, attachment: CommentAttachment | null): boolean {
  return text.trim().length > 0 || attachment !== null
}
