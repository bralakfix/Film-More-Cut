// Aplica un recurso de la biblioteca (botón «Añadir» o soltarlo en la línea de tiempo) con las reglas de `resources.ts`.
import { useCallback } from 'react'
import { useProject } from '../../state/project'
import { useEditor } from '../editor/EditorContext'
import { frameLength } from '../timeline/math'
import { planFor, RESOURCE_MIME, type Resource, type Target } from './resources'

export function useApplyResource(): (resource: Resource, target: Target) => Promise<void> {
  const { edit, editBatch, setError } = useProject()
  const ed = useEditor()
  return useCallback(async (resource, target) => {
    const plan = planFor(resource, target, ed.tracks, ed.mediaById, frameLength(ed.rate))
    if (!plan.ok) {
      setError(plan.reason)
      return
    }
    const r = plan.ops.length === 1 ? await edit(plan.ops[0]) : await editBatch(plan.ops, plan.label)
    const created = r?.info?.clip_id
    if (typeof created === 'string') ed.setSelection(new Set([created]))
  }, [ed, edit, editBatch, setError])
}

/** El recurso que viaja en un arrastre (o null si lo arrastrado no es un recurso). */
export function draggedResource(e: { dataTransfer: DataTransfer }): Resource | null {
  const raw = e.dataTransfer.getData(RESOURCE_MIME)
  if (!raw) return null
  try {
    return JSON.parse(raw) as Resource
  } catch {
    return null
  }
}
