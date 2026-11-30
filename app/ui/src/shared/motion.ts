export function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false
  }
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

export function setMotion(on: boolean): void {
  if (typeof document === 'undefined' || !document.body) {
    return
  }
  document.body.classList.toggle('no-motion', !on)
}

export function isMotionEnabled(): boolean {
  if (prefersReducedMotion()) {
    return false
  }
  if (typeof document !== 'undefined' && document.body?.classList.contains('no-motion')) {
    return false
  }
  return true
}
