import { describe, expect, it } from 'vitest'
import { CAPABILITY_LABEL, MODULE_LABEL, summarize } from '../../app/ui/src/shared/status'
import capabilitySchema from '../../schemas/capability.schema.json'
import modulesSchema from '../../schemas/modules.schema.json'

describe('etiquetas de estado', () => {
  it('cubren todos los estados de capacidad del esquema', () => {
    expect(Object.keys(CAPABILITY_LABEL).sort()).toEqual([...capabilitySchema.$defs.status.enum].sort())
  })

  it('cubren todos los estados de módulo del esquema', () => {
    const statuses = modulesSchema.properties.modules.items.properties.status.enum
    expect(Object.keys(MODULE_LABEL).sort()).toEqual([...statuses].sort())
  })

  it('resumen sin conexión cuenta limitadas como listas', () => {
    expect(summarize(['available', 'degraded', 'planned', 'error'])).toEqual({ ready: 2, pending: 2, total: 4 })
  })
})
