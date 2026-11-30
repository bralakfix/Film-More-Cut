// Vista previa de efectos, máscaras y transiciones con WebGL2. Los efectos y las transiciones son plugins declarativos:
// cada uno trae su fragmento GLSL (`entry.preview_shader`) y un `config_schema`; aquí se envuelve con un prefacio común y
// los parámetros se pasan como uniformes (`u_<nombre>`). La exportación usa el filtro de FFmpeg del mismo plugin; el
// manifiesto declara si el shader es «exact» o «approximate» respecto a ese filtro.
import { maskAlpha, needsTexture, type MaskSpec } from './mask'

export interface ParamSpec {
  type: 'number' | 'integer' | 'boolean' | 'string'
  default: unknown
  enum?: string[]
  format?: string
}
export interface ConfigSchema {
  properties?: Record<string, ParamSpec>
}

export interface EffectDef {
  id: string
  shader: string
  schema: ConfigSchema
  params: Record<string, unknown>
}

/** Máscara del clip tal como está en sus parámetros (campos opcionales; ver `mask.ts`). */
export type MaskDef = MaskSpec

const VERT = `#version 300 es
in vec2 pos;
uniform float u_flip;
out vec2 uv;
void main() {
  uv = vec2(pos.x * 0.5 + 0.5, u_flip > 0.5 ? 0.5 - pos.y * 0.5 : pos.y * 0.5 + 0.5);
  gl_Position = vec4(pos, 0.0, 1.0);
}`

export const MASK_SHADER = `
uniform vec4 u_box;
uniform float u_feather;
uniform float u_ellipse;
uniform float u_invert;
vec4 effect(vec2 uv) {
  vec4 s = src(uv);
  vec2 d = (uv - u_box.xy) / (u_box.zw * 0.5);
  float r = u_ellipse > 0.5 ? length(d) : max(abs(d.x), abs(d.y));
  float a = u_feather > 0.0 ? clamp((1.0 - r) / max(u_feather, 0.000001) * 0.5 + 0.5, 0.0, 1.0) : (r <= 1.0 ? 1.0 : 0.0);
  if (u_invert > 0.5) a = 1.0 - a;
  return vec4(s.rgb, s.a * a);
}`

// Formas nuevas y combinaciones: la opacidad viene de una textura calculada con `maskAlpha` (la misma fórmula que la exportación).
export const MASK_TEX_SHADER = `
uniform sampler2D u_mask;
vec4 effect(vec2 uv) {
  vec4 s = src(uv);
  return vec4(s.rgb, s.a * texture(u_mask, uv).r);
}`

/** Declaraciones `uniform` de los parámetros de un plugin (números y booleanos → float; colores → vec3). */
export function uniformDecls(schema: ConfigSchema): string {
  return Object.entries(schema.properties ?? {})
    .map(([name, spec]) => (spec.format === 'color' ? `uniform vec3 u_${name};` : `uniform float u_${name};`))
    .join('\n')
}

export function effectSource(plugin: string, schema: ConfigSchema): string {
  return `#version 300 es
precision highp float;
uniform sampler2D u_src;
uniform vec2 u_size;
${uniformDecls(schema)}
in vec2 uv;
out vec4 outColor;
vec4 src(vec2 p) { return texture(u_src, p); }
${plugin}
void main() { outColor = effect(uv); }`
}

export function transitionSource(plugin: string, schema: ConfigSchema): string {
  return `#version 300 es
precision highp float;
uniform sampler2D u_a;
uniform sampler2D u_b;
uniform vec2 u_size;
uniform vec2 u_aspect;
uniform float u_progress;
${uniformDecls(schema)}
in vec2 uv;
out vec4 outColor;
// Cada clip se muestra «contenido» (sin recortar) dentro del lienzo, como en la exportación; fuera, negro.
vec4 fetch(sampler2D t, float aspect, vec2 p) {
  float canvas = u_size.x / u_size.y;
  vec2 shown = aspect > canvas ? vec2(1.0, canvas / aspect) : vec2(aspect / canvas, 1.0);
  vec2 q = (p - 0.5) / shown + 0.5;
  if (q.x < 0.0 || q.x > 1.0 || q.y < 0.0 || q.y > 1.0) return vec4(0.0, 0.0, 0.0, 1.0);
  return vec4(texture(t, q).rgb, 1.0);
}
vec4 A(vec2 p) { return fetch(u_a, u_aspect.x, p); }
vec4 B(vec2 p) { return fetch(u_b, u_aspect.y, p); }
${plugin}
void main() { outColor = transition(uv); }`
}

function hexToVec3(hex: unknown): [number, number, number] {
  const m = typeof hex === 'string' ? /^#([0-9a-f]{6})$/i.exec(hex) : null
  if (!m) return [0, 0, 0]
  const n = parseInt(m[1], 16)
  return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255]
}

type Source = HTMLVideoElement | HTMLImageElement | HTMLCanvasElement | ImageBitmap

export function sourceSize(s: Source): [number, number] {
  if (s instanceof HTMLVideoElement) return [s.videoWidth, s.videoHeight]
  if (s instanceof HTMLImageElement) return [s.naturalWidth, s.naturalHeight]
  return [s.width, s.height]
}

/** Tamaño que tiene la imagen de un clip tras ajustarse al lienzo del proyecto («contain»), como en la exportación. */
export function fittedSize(srcW: number, srcH: number, W: number, H: number): [number, number] {
  const k = Math.min(W / srcW, H / srcH)
  return [Math.round(srcW * k), Math.round(srcH * k)]
}

function compile(gl: WebGL2RenderingContext, type: number, src: string): WebGLShader {
  const s = gl.createShader(type)!
  gl.shaderSource(s, src)
  gl.compileShader(s)
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) ?? 'shader')
  return s
}

function link(gl: WebGL2RenderingContext, frag: string): WebGLProgram {
  const p = gl.createProgram()!
  gl.attachShader(p, compile(gl, gl.VERTEX_SHADER, VERT))
  gl.attachShader(p, compile(gl, gl.FRAGMENT_SHADER, frag))
  gl.bindAttribLocation(p, 0, 'pos')
  gl.linkProgram(p)
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) ?? 'link')
  return p
}

function setParams(gl: WebGL2RenderingContext, program: WebGLProgram, schema: ConfigSchema, params: Record<string, unknown>): void {
  for (const [name, spec] of Object.entries(schema.properties ?? {})) {
    const loc = gl.getUniformLocation(program, `u_${name}`)
    if (!loc) continue
    const value = params[name] ?? spec.default
    if (spec.format === 'color') gl.uniform3fv(loc, hexToVec3(value))
    else if (typeof value === 'boolean') gl.uniform1f(loc, value ? 1 : 0)
    else if (typeof value === 'number') gl.uniform1f(loc, value)
    else if (spec.enum) gl.uniform1f(loc, Math.max(0, spec.enum.indexOf(String(value))))
  }
}

function texture(gl: WebGL2RenderingContext): WebGLTexture {
  const t = gl.createTexture()!
  gl.bindTexture(gl.TEXTURE_2D, t)
  for (const [k, v] of [
    [gl.TEXTURE_MIN_FILTER, gl.LINEAR],
    [gl.TEXTURE_MAG_FILTER, gl.LINEAR],
    [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE],
    [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE],
  ] as const) gl.texParameteri(gl.TEXTURE_2D, k, v)
  return t
}

abstract class GLBase {
  readonly canvas: HTMLCanvasElement
  protected gl: WebGL2RenderingContext | null
  protected programs = new Map<string, WebGLProgram | null>()
  failed = new Set<string>()

  constructor() {
    this.canvas = document.createElement('canvas')
    this.gl = this.canvas.getContext('webgl2', { premultipliedAlpha: false, preserveDrawingBuffer: true, antialias: false })
    const gl = this.gl
    if (gl) {
      const buf = gl.createBuffer()
      gl.bindBuffer(gl.ARRAY_BUFFER, buf)
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW)
      gl.enableVertexAttribArray(0)
      gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0)
    }
  }

  get available(): boolean {
    return this.gl !== null
  }

  protected program(key: string, fragment: string): WebGLProgram | null {
    const gl = this.gl!
    if (this.programs.has(key)) return this.programs.get(key)!
    let p: WebGLProgram | null = null
    try {
      p = link(gl, fragment)
    } catch {
      this.failed.add(key)
    }
    this.programs.set(key, p)
    return p
  }

  protected resize(w: number, h: number): void {
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w
      this.canvas.height = h
    }
  }

  dispose(): void {
    const gl = this.gl
    if (gl) {
      for (const p of this.programs.values()) if (p) gl.deleteProgram(p)
      gl.getExtension('WEBGL_lose_context')?.loseContext()
    }
    this.canvas.remove()
    this.gl = null
  }
}

/** Cadena de efectos (y máscara) sobre un video o imagen. El lienzo de salida tiene el tamaño de la fuente. */
export class EffectChain extends GLBase {
  private srcTex: WebGLTexture | null = null
  private pingTex: [WebGLTexture, WebGLTexture] | null = null
  private fbo: WebGLFramebuffer | null = null
  private texSize: [number, number] = [0, 0]
  private maskTex: { key: string; tex: WebGLTexture } | null = null

  /** Textura R8 con la opacidad de la máscara a baja resolución (≤ 256 px de lado largo) y el aspecto del cuadro. */
  private maskTexture(gl: WebGL2RenderingContext, mask: MaskSpec, fitted: [number, number]): WebGLTexture {
    const aspect = fitted[0] / fitted[1]
    const mw = aspect >= 1 ? 256 : Math.max(16, Math.round(256 * aspect))
    const mh = aspect >= 1 ? Math.max(16, Math.round(256 / aspect)) : 256
    const key = JSON.stringify([mask, mw, mh])
    if (this.maskTex?.key === key) return this.maskTex.tex
    if (this.maskTex) gl.deleteTexture(this.maskTex.tex)
    const alpha = maskAlpha(mask, mw, mh)
    const bytes = new Uint8Array(alpha.length)
    for (let i = 0; i < alpha.length; i++) bytes[i] = Math.round(alpha[i] * 255)
    const tex = texture(gl)
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, mw, mh, 0, gl.RED, gl.UNSIGNED_BYTE, bytes)
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4)
    this.maskTex = { key, tex }
    return tex
  }

  /** Dibuja `source` aplicando los efectos y, al final, la máscara. `fitted` es el tamaño del cuadro tras el ajuste al lienzo. */
  draw(source: Source, effects: EffectDef[], mask: MaskDef | null, fitted: [number, number]): boolean {
    const gl = this.gl
    if (!gl) return false
    const [w, h] = sourceSize(source)
    if (!w || !h) return false
    this.resize(w, h)
    if (!this.srcTex) {
      this.srcTex = texture(gl)
      this.fbo = gl.createFramebuffer()
    }
    if (!this.pingTex || this.texSize[0] !== w || this.texSize[1] !== h) {
      if (this.pingTex) this.pingTex.forEach((t) => gl.deleteTexture(t))
      const make = () => {
        const t = texture(gl)
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null)
        return t
      }
      this.pingTex = [make(), make()]
      this.texSize = [w, h]
    }
    gl.activeTexture(gl.TEXTURE0)
    gl.bindTexture(gl.TEXTURE_2D, this.srcTex)
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false)
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false)
    try {
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source)
    } catch {
      return false
    }
    type Pass = { key: string; frag: string; apply: (p: WebGLProgram) => void }
    const passes: Pass[] = effects.map((e) => ({
      key: `fx:${e.id}`,
      frag: effectSource(e.shader, e.schema),
      apply: (p) => setParams(gl, p, e.schema, e.params),
    }))
    if (mask && needsTexture(mask)) {
      const tex = this.maskTexture(gl, mask, fitted)
      gl.activeTexture(gl.TEXTURE0)
      passes.push({
        key: 'mask-tex',
        frag: effectSource(MASK_TEX_SHADER, {}),
        apply: (p) => {
          gl.activeTexture(gl.TEXTURE1)
          gl.bindTexture(gl.TEXTURE_2D, tex)
          gl.uniform1i(gl.getUniformLocation(p, 'u_mask'), 1)
          gl.activeTexture(gl.TEXTURE0)
        },
      })
    } else if (mask) {
      const m = { x: mask.x ?? 0.5, y: mask.y ?? 0.5, w: mask.w ?? 0.6, h: mask.h ?? 0.6, feather: mask.feather ?? 0.05, ellipse: (mask.shape ?? 'ellipse') === 'ellipse', invert: mask.invert ?? false }
      passes.push({
        key: 'mask',
        frag: effectSource(MASK_SHADER, {}),
        apply: (p) => {
          gl.uniform4f(gl.getUniformLocation(p, 'u_box'), m.x, m.y, m.w, m.h)
          gl.uniform1f(gl.getUniformLocation(p, 'u_feather'), m.feather)
          gl.uniform1f(gl.getUniformLocation(p, 'u_ellipse'), m.ellipse ? 1 : 0)
          gl.uniform1f(gl.getUniformLocation(p, 'u_invert'), m.invert ? 1 : 0)
        },
      })
    }
    let input: WebGLTexture = this.srcTex
    passes.forEach((pass, i) => {
      const program = this.program(pass.key, pass.frag)
      const last = i === passes.length - 1
      if (!program) return
      gl.useProgram(program)
      gl.bindFramebuffer(gl.FRAMEBUFFER, last ? null : this.fbo)
      const target = this.pingTex![i % 2]
      if (!last) gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, target, 0)
      gl.viewport(0, 0, w, h)
      gl.activeTexture(gl.TEXTURE0)
      gl.bindTexture(gl.TEXTURE_2D, input)
      gl.uniform1i(gl.getUniformLocation(program, 'u_src'), 0)
      gl.uniform2f(gl.getUniformLocation(program, 'u_size'), fitted[0], fitted[1])
      gl.uniform1f(gl.getUniformLocation(program, 'u_flip'), last ? 1 : 0)
      pass.apply(program)
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
      input = target
    })
    gl.bindFramebuffer(gl.FRAMEBUFFER, null)
    return passes.length > 0 && this.failed.size === 0
  }
}

/** Mezcla de dos fotogramas con el shader de una transición (lienzo del tamaño de la vista previa). */
export class TransitionRenderer extends GLBase {
  private texA: WebGLTexture | null = null
  private texB: WebGLTexture | null = null

  draw(
    a: Source, b: Source, progress: number, plugin: { id: string; shader: string; schema: ConfigSchema; params: Record<string, unknown> },
    size: [number, number],
  ): boolean {
    const gl = this.gl
    if (!gl) return false
    const program = this.program(`tr:${plugin.id}`, transitionSource(plugin.shader, plugin.schema))
    if (!program) return false
    this.resize(size[0], size[1])
    this.texA ??= texture(gl)
    this.texB ??= texture(gl)
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false)
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false)
    const [aw, ah] = sourceSize(a)
    const [bw, bh] = sourceSize(b)
    if (!aw || !bw) return false
    try {
      gl.activeTexture(gl.TEXTURE0)
      gl.bindTexture(gl.TEXTURE_2D, this.texA)
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, a)
      gl.activeTexture(gl.TEXTURE1)
      gl.bindTexture(gl.TEXTURE_2D, this.texB)
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, b)
    } catch {
      return false
    }
    gl.useProgram(program)
    gl.bindFramebuffer(gl.FRAMEBUFFER, null)
    gl.viewport(0, 0, size[0], size[1])
    gl.uniform1i(gl.getUniformLocation(program, 'u_a'), 0)
    gl.uniform1i(gl.getUniformLocation(program, 'u_b'), 1)
    gl.uniform2f(gl.getUniformLocation(program, 'u_size'), size[0], size[1])
    gl.uniform2f(gl.getUniformLocation(program, 'u_aspect'), aw / ah, bw / bh)
    gl.uniform1f(gl.getUniformLocation(program, 'u_progress'), Math.min(1, Math.max(0, progress)))
    gl.uniform1f(gl.getUniformLocation(program, 'u_flip'), 1)
    setParams(gl, program, plugin.schema, plugin.params)
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
    return true
  }
}
