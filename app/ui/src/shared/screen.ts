// ¿Está a la vista la pantalla que contiene este componente? El editor sigue montado (oculto) mientras se navega por el
// inicio o la caja de herramientas para no perder su estado; sus atajos de teclado y la reproducción solo actúan si está
// activo.
import { createContext, useContext } from 'react'

export const ScreenActiveCtx = createContext(true)

export const useScreenActive = () => useContext(ScreenActiveCtx)
