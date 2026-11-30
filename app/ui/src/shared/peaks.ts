/** Mayor de los picos (con un mínimo). Un bucle, no `Math.max(...picos)`: un medio de horas tiene cientos de miles de picos y
 *  esparcirlos como argumentos desborda la pila («Maximum call stack size exceeded») y tumba el editor. */
export function maxPeak(peaks: ArrayLike<number>, floor: number): number {
  let max = floor
  for (let i = 0; i < peaks.length; i++) if (peaks[i] > max) max = peaks[i]
  return max
}
