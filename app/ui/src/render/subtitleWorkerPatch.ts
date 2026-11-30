// Se evalúa ANTES que el trabajador de JASSUB (ver subtitleWorker.ts): sus dibujantes (WebGL2, WebGL1 y 2D) crean el
// lienzo con `desynchronized: true`. En Windows con GPU, Chromium presenta ese lienzo de baja latencia por su cuenta y
// el vídeo que hay debajo deja de verse en pantalla: solo quedan los subtítulos sobre negro (reproducido en la pantalla
// real con un proyecto vertical; las capturas del compositor de Chromium sí mostraban el vídeo). Sin `desynchronized`
// el lienzo se compone con el resto de la página.
const getContext = OffscreenCanvas.prototype.getContext as (this: OffscreenCanvas, type: string, options?: unknown) => unknown

export function withoutDesynchronized(options: unknown): unknown {
  return options && typeof options === 'object' ? { ...options, desynchronized: false } : options
}

OffscreenCanvas.prototype.getContext = function (this: OffscreenCanvas, type: string, options?: unknown) {
  return getContext.call(this, type, withoutDesynchronized(options))
} as typeof OffscreenCanvas.prototype.getContext
