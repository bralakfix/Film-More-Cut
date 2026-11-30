// Vista previa del color: aplica la LUT 3D del clip con WebGL2 (interpolación trilineal por hardware).
// Es la MISMA tabla que la exportación aplica con `lut3d` de FFmpeg (la genera el motor de Python), así que la vista
// previa y el archivo exportado coinciden salvo cuantización: la prueba «golden» compara ambos.

const VERT = `#version 300 es
in vec2 pos;
out vec2 uv;
void main() {
  uv = vec2(pos.x * 0.5 + 0.5, 0.5 - pos.y * 0.5);
  gl_Position = vec4(pos, 0.0, 1.0);
}`

const FRAG = `#version 300 es
precision highp float;
precision highp sampler3D;
in vec2 uv;
out vec4 outColor;
uniform sampler2D tex;
uniform sampler3D lut;
uniform float size;
void main() {
  vec3 c = clamp(texture(tex, uv).rgb, 0.0, 1.0);
  // Centro de texel: (c·(N−1) + 0,5) / N
  vec3 p = (c * (size - 1.0) + 0.5) / size;
  outColor = vec4(texture(lut, p).rgb, 1.0);
}`

export const LUT_SIZE = 33

export type GradeSource = HTMLVideoElement | HTMLImageElement | HTMLCanvasElement | ImageBitmap

export class ColorGrader {
  readonly canvas: HTMLCanvasElement
  private gl: WebGL2RenderingContext | null
  private program: WebGLProgram | null = null
  private videoTex: WebGLTexture | null = null
  private lutTex: WebGLTexture | null = null
  private lutSize = LUT_SIZE
  private hasLut = false
  /** Precisión con la que se subió la tabla: «float32» (exacta) o «uint8» (equipos sin filtrado de texturas flotantes). */
  precision: 'float32' | 'uint8' = 'float32'

  constructor() {
    this.canvas = document.createElement('canvas')
    this.gl = this.canvas.getContext('webgl2', { premultipliedAlpha: false, preserveDrawingBuffer: true, antialias: false })
    if (this.gl) this.init(this.gl)
  }

  get available(): boolean {
    return this.gl !== null && this.program !== null
  }
  get ready(): boolean {
    return this.available && this.hasLut
  }

  private init(gl: WebGL2RenderingContext): void {
    const compile = (type: number, src: string) => {
      const s = gl.createShader(type)!
      gl.shaderSource(s, src)
      gl.compileShader(s)
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) ?? 'shader')
      return s
    }
    try {
      const program = gl.createProgram()!
      gl.attachShader(program, compile(gl.VERTEX_SHADER, VERT))
      gl.attachShader(program, compile(gl.FRAGMENT_SHADER, FRAG))
      gl.linkProgram(program)
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program) ?? 'link')
      this.program = program
      const buf = gl.createBuffer()
      gl.bindBuffer(gl.ARRAY_BUFFER, buf)
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW)
      const loc = gl.getAttribLocation(program, 'pos')
      gl.enableVertexAttribArray(loc)
      gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0)
      this.videoTex = gl.createTexture()
      gl.bindTexture(gl.TEXTURE_2D, this.videoTex)
      for (const [k, v] of [
        [gl.TEXTURE_MIN_FILTER, gl.LINEAR],
        [gl.TEXTURE_MAG_FILTER, gl.LINEAR],
        [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE],
        [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE],
      ] as const) gl.texParameteri(gl.TEXTURE_2D, k, v)
    } catch {
      this.program = null
    }
  }

  /** Sube la tabla 3D (float32 RGB, el rojo varía más rápido: el orden de un .cube y de una textura 3D). */
  setLut(data: Float32Array, size = LUT_SIZE): void {
    const gl = this.gl
    if (!gl || !this.program) return
    if (this.lutTex) gl.deleteTexture(this.lutTex)
    this.lutTex = gl.createTexture()
    this.lutSize = size
    gl.activeTexture(gl.TEXTURE1)
    gl.bindTexture(gl.TEXTURE_3D, this.lutTex)
    const floatLinear = gl.getExtension('OES_texture_float_linear') !== null
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1)
    if (floatLinear) {
      gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGB32F, size, size, size, 0, gl.RGB, gl.FLOAT, data)
      this.precision = 'float32'
    } else {
      const bytes = new Uint8Array(data.length)
      for (let i = 0; i < data.length; i++) bytes[i] = Math.round(Math.min(1, Math.max(0, data[i])) * 255)
      gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGB8, size, size, size, 0, gl.RGB, gl.UNSIGNED_BYTE, bytes)
      this.precision = 'uint8'
    }
    for (const [k, v] of [
      [gl.TEXTURE_MIN_FILTER, gl.LINEAR],
      [gl.TEXTURE_MAG_FILTER, gl.LINEAR],
      [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE],
      [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE],
      [gl.TEXTURE_WRAP_R, gl.CLAMP_TO_EDGE],
    ] as const) gl.texParameteri(gl.TEXTURE_3D, k, v)
    this.hasLut = true
  }

  /** Dibuja `source` con la tabla. El lienzo toma el tamaño de la fuente. Devuelve false si no se pudo. */
  draw(source: GradeSource): boolean {
    const gl = this.gl
    if (!gl || !this.program || !this.hasLut) return false
    const w = source instanceof HTMLVideoElement ? source.videoWidth : source instanceof HTMLImageElement ? source.naturalWidth : source.width
    const h = source instanceof HTMLVideoElement ? source.videoHeight : source instanceof HTMLImageElement ? source.naturalHeight : source.height
    if (!w || !h) return false
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w
      this.canvas.height = h
    }
    gl.viewport(0, 0, w, h)
    gl.useProgram(this.program)
    gl.activeTexture(gl.TEXTURE0)
    gl.bindTexture(gl.TEXTURE_2D, this.videoTex)
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false)
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false)
    try {
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source)
    } catch {
      return false
    }
    gl.activeTexture(gl.TEXTURE1)
    gl.bindTexture(gl.TEXTURE_3D, this.lutTex)
    gl.uniform1i(gl.getUniformLocation(this.program, 'tex'), 0)
    gl.uniform1i(gl.getUniformLocation(this.program, 'lut'), 1)
    gl.uniform1f(gl.getUniformLocation(this.program, 'size'), this.lutSize)
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
    return true
  }

  dispose(): void {
    const gl = this.gl
    if (gl) {
      if (this.videoTex) gl.deleteTexture(this.videoTex)
      if (this.lutTex) gl.deleteTexture(this.lutTex)
      if (this.program) gl.deleteProgram(this.program)
      gl.getExtension('WEBGL_lose_context')?.loseContext()
    }
    this.canvas.remove()
    this.gl = null
    this.program = null
  }
}
