// Contrato: A(uv) y B(uv) leen los clips que salen y entran; u_progress va de 0 a 1; u_size es el tamaño en píxeles.

vec4 transition(vec2 uv) {
  float H = u_size.y;
  float zy = (H - 1.0) - floor(uv.y * H) + floor(H * u_progress);
  float src_y = zy < H ? (H - 1.0 - zy) : (H - 1.0 - (zy - H));
  vec2 p = vec2(uv.x, (src_y + 0.5) / H);
  return zy < H ? A(p) : B(p);
}
