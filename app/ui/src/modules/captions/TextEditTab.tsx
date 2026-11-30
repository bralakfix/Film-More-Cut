import { useMemo, useState } from 'react'
import { Scissors } from 'lucide-react'
import { post } from '../../api/client'
import { useProject } from '../../state/project'
import { useEditor, usePlayerSnapshot } from '../editor/EditorContext'
import { flatWords, picksOf, selectionRange, selectionText, wordAt } from './textedit'

/** Cortar por texto: la transcripción del montaje como texto corrido. Clic en una palabra salta a ella; Mayús+clic
 * amplía la selección; «Cortar» (o Supr) quita ese tramo del montaje en todas las pistas, como un paso que se deshace. */
export function TextEditTab() {
  const ed = useEditor()
  const { refresh, setError } = useProject()
  const words = useMemo(() => flatWords(ed.captions?.cues ?? []), [ed.captions])
  const [anchor, setAnchor] = useState<number | null>(null)
  const [focus, setFocus] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const snap = usePlayerSnapshot(ed.player)
  const playing = wordAt(words, snap.time)
  const range = selectionRange(anchor, focus, words.length)
  const chosen = range ? range[1] - range[0] + 1 : 0

  const pick = (i: number, extend: boolean) => {
    if (extend && anchor !== null) {
      setFocus(i)
      return
    }
    setAnchor(i)
    setFocus(i)
    ed.actions.seek(words[i].start)
  }

  const cut = async () => {
    if (!range || busy) return
    setBusy(true)
    try {
      await post('/api/project/transcript/cut', { words: picksOf(words, range) })
      setAnchor(null)
      setFocus(null)
      await refresh()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  if (!words.length) {
    return (
      <p className="muted small">
        No hay transcripción en el montaje. Genérala en la pestaña «Texto» (con un medio que tenga voz en la línea de tiempo) y aquí podrás
        cortar el vídeo borrando palabras.
      </p>
    )
  }

  return (
    <div className="text-edit">
      <div className="row text-edit-bar">
        <button className="primary" onClick={() => void cut()} disabled={!range || busy} title="Quita del montaje lo que dicen las palabras elegidas (Supr)">
          <Scissors size={14} aria-hidden /> Cortar {chosen > 0 ? `${chosen} palabra${chosen === 1 ? '' : 's'}` : ''}
        </button>
        {range && (
          <button onClick={() => { setAnchor(null); setFocus(null) }} disabled={busy}>
            Quitar selección
          </button>
        )}
        <span className="muted small grow">{range ? `«${selectionText(words, range)}»` : 'Clic en una palabra: va a ese punto. Mayús+clic: elige hasta ahí.'}</span>
      </div>
      <div
        className="text-edit-body"
        role="listbox"
        aria-label="Transcripción del montaje"
        aria-multiselectable="true"
        tabIndex={0}
        onKeyDown={(e) => {
          if ((e.key === 'Delete' || e.key === 'Backspace') && range) {
            e.preventDefault()
            e.stopPropagation() // el Supr del editor borraría los clips seleccionados
            void cut()
          }
          if (e.key === 'Escape') {
            setAnchor(null)
            setFocus(null)
          }
        }}
      >
        {words.map((w, i) => {
          const selected = !!range && i >= range[0] && i <= range[1]
          const newCue = i > 0 && words[i - 1].cueId !== w.cueId
          return (
            <span key={w.key}>
              {newCue && <span className="text-edit-break" aria-hidden> </span>}
              <span
                role="option"
                aria-selected={selected}
                className={`text-word${selected ? ' selected' : ''}${i === playing ? ' playing' : ''}`}
                onClick={(e) => pick(i, e.shiftKey)}
              >
                {w.text}
              </span>{' '}
            </span>
          )
        })}
      </div>
      <p className="muted small">
        El corte va del principio de la primera palabra al comienzo de la siguiente (con como mucho medio segundo de pausa detrás) y quita ese
        tramo de todas las pistas, cerrando el hueco. Ctrl+Z lo deshace. Los tiempos de Whisper pueden desviarse unas centésimas: revisa el
        corte en el visor.
      </p>
    </div>
  )
}
