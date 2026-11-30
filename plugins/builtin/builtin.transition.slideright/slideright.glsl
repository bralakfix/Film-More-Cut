// Contrato: A(uv) y B(uv) leen los clips que salen y entran; u_progress va de 0 a 1; u_size es el tamaño en píxeles.

vec4 transition(vec2 uv) {
  float W = u_size.x;
  float zx = (W - 1.0) - floor(uv.x * W) + floor(W * u_progress);
  float src_x = zx < W ? (W - 1.0 - zx) : (W - 1.0 - (zx - W));
  vec2 p = vec2((src_x + 0.5) / W, uv.y);
  return zx < W ? A(p) : B(p);
}
