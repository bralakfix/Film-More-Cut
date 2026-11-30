// Contrato: A(uv) y B(uv) leen los clips que salen y entran; u_progress va de 0 a 1; u_size es el tamaño en píxeles.

vec4 transition(vec2 uv) {
  float H = u_size.y;
  float zy = floor(uv.y * H) + floor(H * u_progress);
  return zy < H ? A(vec2(uv.x, (zy + 0.5) / H)) : B(vec2(uv.x, (zy - H + 0.5) / H));
}
