// Plugins del editor para la vista previa: lista (con su esquema de parámetros) y shaders GLSL, cargados una sola vez.
import { api, bridge } from '../api/client'
import type { PluginInfo } from '../api/types'

type Listener = () => void

class PluginStore {
  list: PluginInfo[] = []
  private shaders = new Map<string, string | null>()
  private pending = new Set<string>()
  private listeners = new Set<Listener>()
  private loading: Promise<void> | null = null

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn)
    return () => this.listeners.delete(fn)
  }

  private emit(): void {
    this.listeners.forEach((fn) => fn())
  }

  /** Carga la lista de plugins (una vez; `force` la repite). */
  load(force = false): Promise<void> {
    if (this.loading && !force) return this.loading
    this.loading = api<{ plugins: PluginInfo[] }>('/api/plugins')
      .then((r) => {
        this.list = r.plugins
        this.emit()
      })
      .catch(() => undefined)
    return this.loading
  }

  get(id: string): PluginInfo | undefined {
    return this.list.find((p) => p.id === id)
  }

  ofType(type: string): PluginInfo[] {
    return this.list.filter((p) => p.type === type && p.status === 'loaded')
  }

  /** Shader GLSL de un plugin, o null si todavía no llegó (se pide y se avisa a los oyentes al recibirlo). */
  shader(id: string): string | null {
    if (this.shaders.has(id)) return this.shaders.get(id) ?? null
    if (!this.pending.has(id)) {
      this.pending.add(id)
      const b = bridge()
      fetch(`${b.apiBase}/api/plugins/${encodeURIComponent(id)}/shader`, { headers: b.token ? { 'X-Vedit-Token': b.token } : {} })
        .then((r) => (r.ok ? r.text() : null))
        .catch(() => null)
        .then((text) => {
          this.shaders.set(id, text)
          this.pending.delete(id)
          this.emit()
        })
    }
    return null
  }
}

export const pluginStore = new PluginStore()
