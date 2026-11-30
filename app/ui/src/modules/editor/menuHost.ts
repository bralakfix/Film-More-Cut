// El editor entrega a la barra de menús (que vive en App, encima de él) sus órdenes y el estado que las habilita.
import { createContext } from 'react'
import type { EditorCommands } from './menus'

export const MenuHostCtx = createContext<(commands: EditorCommands | null) => void>(() => undefined)
