import { describe, expect, it } from 'vitest'
import opsSource from '../../engine/src/vedit_engine/timeline/ops.py?raw'
import schema from '../../schemas/project.schema.json'
import { MARKER_COLORS, neighbourMarker, type Marker } from '../../app/ui/src/modules/editor/EditorContext'

// Fase 10: marcadores de la línea de tiempo. Los colores de la interfaz deben ser los mismos que admiten el motor y el
// esquema (si no, un color elegido en el diálogo sería rechazado al guardar).

const m = (id: string, time: number): Marker => ({ id, time, color: 'orange' })

describe('marcadores', () => {
  it('usa los mismos colores que el motor y el esquema', () => {
    const engine = /MARKER_COLORS = \(([^)]*)\)/.exec(opsSource)![1].match(/"(\w+)"/g)!.map((s) => s.slice(1, -1))
    const enumColors = (schema as any).$defs.timeline.properties.markers.items.properties.color.enum
    expect(MARKER_COLORS.map((c) => c.id)).toEqual(engine)
    expect(enumColors).toEqual(engine)
  })

  it('salta al marcador siguiente o anterior, sin quedarse en el actual', () => {
    const markers = [m('c', 300), m('a', 100), m('b', 200)]
    expect(neighbourMarker(markers, 100, 1)?.id).toBe('b')
    expect(neighbourMarker(markers, 150, 1)?.id).toBe('b')
    expect(neighbourMarker(markers, 200, -1)?.id).toBe('a')
    expect(neighbourMarker(markers, 50, -1)).toBeNull()
    expect(neighbourMarker(markers, 300, 1)).toBeNull()
    expect(neighbourMarker([], 0, 1)).toBeNull()
  })
})
