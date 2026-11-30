// Barra de la línea de tiempo en una fila de iconos: cada botón lleva su nombre y su atajo en el texto
// de ayuda. Pegar y Añadir pista despliegan sus opciones con el mismo menú que el clic derecho.
import { useRef, useState } from 'react'
import {
  AudioWaveform, BetweenHorizontalStart, ChevronDown, ClipboardPaste, Copy, Flag, FoldHorizontal, Group, Link, ListPlus, Magnet,
  Maximize2, Replace, Scissors, Trash, Ungroup, Unlink, ZoomIn, ZoomOut, type LucideIcon,
} from 'lucide-react'
import { ContextMenu, type MenuEntry } from '../../shared/ContextMenu'
import { useEditor } from '../editor/EditorContext'
import { type ActionId, comboLabel } from '../editor/shortcuts'
import { useKeymap } from '../editor/useKeymap'

function Tool({ icon: Icon, label, shortcut, hint, on, ...rest }: {
  icon: LucideIcon
  label: string
  shortcut?: string
  hint?: string
  on?: boolean
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      className={`tl-tool ${on ? 'on' : ''}`}
      aria-label={label}
      aria-pressed={on}
      title={`${label}${shortcut ? ` (${shortcut})` : ''}${hint ? `\n${hint}` : ''}`}
      {...rest}
    >
      <Icon size={17} aria-hidden />
    </button>
  )
}

interface Props {
  selectionSize: number
  selectedVideo: boolean
  selectedLinked: boolean
  selectedGrouped: boolean
  zoomOut: () => void
  zoomIn: () => void
  zoomLog: { min: number; max: number; value: number; set: (log: number) => void }
  fit: () => void
}

export function TimelineToolbar({ selectionSize, selectedVideo, selectedLinked, selectedGrouped, zoomOut, zoomIn, zoomLog, fit }: Props) {
  const ed = useEditor()
  const keymap = useKeymap()
  const k = (id: ActionId) => (keymap[id][0] ? comboLabel(keymap[id][0]) : undefined)
  const a = ed.actions
  const [menu, setMenu] = useState<{ x: number; y: number; items: MenuEntry[] } | null>(null)
  const pasteBtn = useRef<HTMLButtonElement>(null)
  const trackBtn = useRef<HTMLButtonElement>(null)
  const none = selectionSize === 0
  const openBelow = (el: HTMLElement | null, items: MenuEntry[]) => {
    const r = el?.getBoundingClientRect()
    if (r) setMenu({ x: r.left, y: r.bottom + 2, items })
  }
  const hasClipboard = ed.clipboard.length > 0

  return (
    <div className="tl-toolbar" role="toolbar" aria-label="Herramientas de la línea de tiempo">
      <Tool icon={Scissors} label="Dividir en el cabezal" shortcut={k('split')} onClick={a.split} />
      <Tool icon={Trash} label="Eliminar" shortcut={k('delete')} disabled={none} onClick={() => a.deleteSelected(false)} />
      <Tool icon={FoldHorizontal} label="Eliminar y cerrar hueco" shortcut={k('deleteRipple')} disabled={none} onClick={() => a.deleteSelected(true)} />
      <span className="tl-sep" />
      <Tool icon={Copy} label="Copiar" shortcut={k('copy')} hint={`Copia los clips seleccionados y los vinculados a ellos${k('cut') ? ` (cortar: ${k('cut')})` : ''}`} disabled={none}
        onClick={() => a.copy(false)} />
      <button
        ref={pasteBtn}
        className="tl-tool tl-split-btn"
        disabled={!hasClipboard}
        aria-label="Pegar"
        aria-haspopup="menu"
        title={`Pegar en el cabezal${k('paste') ? ` (${k('paste')})` : ''} · más opciones`}
        onClick={() =>
          openBelow(pasteBtn.current, [
            { label: 'Pegar', shortcut: k('paste'), onSelect: () => a.paste('normal') },
            { label: 'Pegar insertando', shortcut: k('pasteInsert'), onSelect: () => a.paste('insert') },
            { label: 'Pegar sobrescribiendo', onSelect: () => a.paste('overwrite') },
            'separator',
            { label: 'Pegar atributos…', shortcut: k('pasteAttributes'), disabled: none, onSelect: ed.openPasteAttributes },
          ])
        }
      >
        <ClipboardPaste size={17} aria-hidden />
        <ChevronDown size={12} aria-hidden />
      </button>
      <Tool icon={BetweenHorizontalStart} label="Insertar el medio elegido" shortcut={k('insertSource')} disabled={!ed.sourceId}
        hint="Divide lo que haya en el cabezal y desplaza lo que sigue. Pista: la seleccionada o la primera compatible."
        onClick={() => a.placeSource('insert')} />
      <Tool icon={Replace} label="Sobrescribir con el medio elegido" shortcut={k('overwriteSource')} disabled={!ed.sourceId}
        hint="Sustituye lo que haya debajo del cabezal sin desplazar nada." onClick={() => a.placeSource('overwrite')} />
      <span className="tl-sep" />
      {selectedGrouped ? (
        <Tool icon={Ungroup} label="Desagrupar" shortcut={k('ungroup')} onClick={a.ungroup} />
      ) : (
        <Tool icon={Group} label="Agrupar" shortcut={k('group')} hint="Se seleccionan, mueven, copian y eliminan juntos." disabled={selectionSize < 2}
          onClick={a.group} />
      )}
      {selectedLinked ? (
        <Tool icon={Unlink} label="Desvincular" shortcut={k('unlink')} onClick={a.unlink} />
      ) : (
        <Tool icon={Link} label="Vincular" shortcut={k('link')} hint="Clips de pistas distintas que coinciden en el tiempo." disabled={selectionSize < 2}
          onClick={a.link} />
      )}
      <Tool icon={AudioWaveform} label="Separar audio" shortcut={k('detachAudio')} hint="Pasa el sonido de los vídeos seleccionados a una pista de audio, vinculado."
        disabled={!selectedVideo} onClick={a.detachAudio} />
      <span className="tl-sep" />
      <Tool icon={Flag} label="Añadir marcador" shortcut={k('marker')} hint={`${k('editMarker') ?? 'Sin atajo'} lo edita; ${k('prevMarker') ?? '—'} / ${k('nextMarker') ?? '—'} salta entre marcadores.`} onClick={a.addMarker} />
      <button
        ref={trackBtn}
        className="tl-tool tl-split-btn"
        aria-label="Añadir pista"
        aria-haspopup="menu"
        title="Añadir pista"
        onClick={() =>
          openBelow(trackBtn.current, [
            { label: 'Vídeo', onSelect: () => a.addTrack('video') },
            { label: 'Audio', onSelect: () => a.addTrack('audio') },
            { label: 'Música', onSelect: () => a.addTrack('music') },
            { label: 'Voz', onSelect: () => a.addTrack('voice') },
            { label: 'Gráficos', onSelect: () => a.addTrack('graphics') },
          ])
        }
      >
        <ListPlus size={17} aria-hidden />
        <ChevronDown size={12} aria-hidden />
      </button>
      <span className="spacer" />
      <Tool icon={Magnet} label="Imán" shortcut={k('snap')} hint="Pega a bordes de clips, marcadores y cabezal." on={ed.snap} onClick={() => ed.setSnap(!ed.snap)} />
      <span className="tl-sep" />
      <Tool icon={ZoomOut} label="Alejar" shortcut={k('zoomOut')} onClick={zoomOut} />
      <input
        className="tl-zoom"
        type="range"
        min={zoomLog.min}
        max={zoomLog.max}
        step={0.01}
        value={zoomLog.value}
        onChange={(e) => zoomLog.set(Number(e.target.value))}
        aria-label="Zoom de la línea de tiempo"
        title="Zoom (Ctrl + rueda, centrado en el puntero)"
      />
      <Tool icon={ZoomIn} label="Acercar" shortcut={k('zoomIn')} onClick={zoomIn} />
      <Tool icon={Maximize2} label="Ajustar el montaje a la ventana" onClick={fit} />
      {menu && <ContextMenu x={menu.x} y={menu.y} items={menu.items} onClose={() => setMenu(null)} />}
    </div>
  )
}
