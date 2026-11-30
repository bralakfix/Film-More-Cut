import { describe, expect, it } from 'vitest'
import type { MediaItem } from '../../app/ui/src/api/types'
import {
  attachmentLabel, canAdd, commentBody, isImagePath, type StickerCatalog,
} from '../../app/ui/src/modules/review/attachments'

const catalog: StickerCatalog = {
  stickers: [{ key: 'star', template: 'builtin.graphics.sticker-starburst', label: 'destello estelar', positionable: true }],
  positions: [{ key: 'top_right', label: 'arriba a la derecha' }],
}
const img = { id: 'm1', path: 'D:\\fotos\\logo.png', kind: 'image' } as MediaItem

describe('adjuntos de un comentario (etapa 11)', () => {
  it('solo acepta imágenes al importar', () => {
    expect(isImagePath('C:\\a\\b.PNG')).toBe(true)
    expect(isImagePath('x.webp')).toBe(true)
    expect(isImagePath('x.gif')).toBe(true)
    expect(isImagePath('x.mp4')).toBe(false)
    expect(isImagePath('sin-extension')).toBe(false)
  })

  it('con un adjunto se puede añadir sin texto, y el cuerpo lo lleva', () => {
    expect(canAdd('  ', null)).toBe(false)
    expect(canAdd('', { kind: 'image', media_id: 'm1' })).toBe(true)
    expect(commentBody(' ', 'graphic', 10, { kind: 'image', media_id: 'm1' })).toEqual({
      text: '', type: 'graphic', time: 10, attachment: { kind: 'image', media_id: 'm1' },
    })
    expect(commentBody('hola', 'general', 0, null)).toEqual({ text: 'hola', type: 'general', time: 0 })
  })

  it('describe el adjunto con su nombre y su posición', () => {
    expect(attachmentLabel({ kind: 'image', media_id: 'm1', position: 'top_right' }, [img], catalog)).toBe('Imagen: logo.png · arriba a la derecha')
    expect(attachmentLabel({ kind: 'sticker', template: 'builtin.graphics.sticker-starburst' }, [], catalog)).toBe('Sticker: destello estelar')
    expect(attachmentLabel({ kind: 'image', media_id: 'borrada' }, [img], catalog)).toBe('Imagen que ya no está en el proyecto')
  })
})
