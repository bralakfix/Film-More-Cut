/** Entrega como mucho un valor por fotograma (A9-P1): el último que llegó. El ratón da más eventos `pointermove` que
 * fotogramas pinta la pantalla, y cada `setState` de la línea de tiempo cuesta un render. */
export function latestPerFrame<T>(
  apply: (value: T) => void,
  raf: (cb: () => void) => number = (cb) => requestAnimationFrame(cb),
  caf: (id: number) => void = (id) => cancelAnimationFrame(id),
) {
  let id = 0
  let pending: T
  return {
    push(value: T) {
      pending = value
      if (!id) {
        id = raf(() => {
          id = 0
          apply(pending)
        })
      }
    },
    /** Descarta lo pendiente (al soltar: el estado final lo fija quien llama). */
    cancel() {
      if (id) caf(id)
      id = 0
    },
  }
}
