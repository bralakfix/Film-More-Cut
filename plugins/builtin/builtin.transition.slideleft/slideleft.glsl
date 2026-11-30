// Contrato: A(uv) y B(uv) leen los clips que salen y entran; u_progress va de 0 a 1; u_size es el tamaño en píxeles.

vec4 transition(vec2 uv) {
  float W = u_size.x;
  float zx = floor(uv.x * W) + floor(W * u_progress);
  return zx < W ? A(vec2((zx + 0.5) / W, uv.y)) : B(vec2((zx - W + 0.5) / W, uv.y));
}
