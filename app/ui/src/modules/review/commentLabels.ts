import type { CommentStatus, CommentType } from '../../api/types'

/** Nombres de los tipos y estados de un comentario (el panel de comentarios y la franja de la línea de tiempo). */
export const COMMENT_TYPES: Record<CommentType, string> = {
  general: 'General', cut: 'Corte', captions: 'Subtítulos', audio: 'Audio', graphic: 'Gráfico', color: 'Color', other: 'Otro',
}
export const COMMENT_STATUSES: Record<CommentStatus, string> = {
  pending: 'Pendiente', processed: 'Procesado', accepted: 'Aceptado', rejected: 'Rechazado',
}
