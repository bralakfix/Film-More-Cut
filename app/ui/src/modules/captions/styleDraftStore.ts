// Dónde vive el borrador del estilo de subtítulos: fuera de los componentes, para que siga ahí al cambiar de pestaña
// del panel (o de panel) aunque el editor de estilo se desmonte. Es de un proyecto: al abrir otro se descarta.
import { useEffect, useSyncExternalStore } from 'react'
import type { CaptionStyle } from '../../api/types'
import { createDraft, isDirty, rebase, type StyleDraft } from './styleDraft'

interface State {
  project: string
  draft: StyleDraft
  sample: string
}

export const DEFAULT_SAMPLE = 'Así se verán tus subtítulos en el vídeo'

let state: State | null = null
const listeners = new Set<() => void>()
const emit = () => listeners.forEach((l) => l())
const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => listeners.delete(l)
}

function set(next: State | null) {
  state = next
  emit()
}

/** Al abrir otro proyecto (o cerrarlo), el borrador del anterior se descarta aunque el panel no esté a la vista. */
export function discardStyleDraftUnless(project: string | null | undefined): void {
  if (state && state.project !== project) set(null)
}

/** El borrador del proyecto `project` (su ruta) sobre el estilo `style` del proyecto. Lo crea si no hay, lo descarta si
 *  es de otro proyecto y lo reconcilia cuando el estilo del proyecto cambia (ver `rebase`). */
export function useStyleDraft(project: string | null, style: CaptionStyle | undefined) {
  const current = useSyncExternalStore(subscribe, () => state)

  useEffect(() => {
    if (!project || !style) return
    if (!state || state.project !== project) return set({ project, draft: createDraft(style), sample: state?.project === project ? state.sample : DEFAULT_SAMPLE })
    // Sin cambios pendientes, el borrador sigue al proyecto; con cambios, se reconcilia sin perder nada.
    const next = isDirty(state.draft) || state.draft.conflicts.length ? rebase(state.draft, style) : createDraft(style)
    if (next !== state.draft && JSON.stringify(next) !== JSON.stringify(state.draft)) set({ ...state, draft: next })
  }, [project, style])

  const mine = current && current.project === project ? current : null
  return {
    draft: mine?.draft ?? null,
    sample: mine?.sample ?? DEFAULT_SAMPLE,
    update(fn: (d: StyleDraft) => StyleDraft) {
      if (state && state.project === project) set({ ...state, draft: fn(state.draft) })
    },
    setSample(sample: string) {
      if (state && state.project === project) set({ ...state, sample })
    },
    /** «Cancelar»: vuelve al estilo del proyecto. */
    reset(base: CaptionStyle) {
      if (state && state.project === project) set({ ...state, draft: createDraft(base) })
    },
  }
}
