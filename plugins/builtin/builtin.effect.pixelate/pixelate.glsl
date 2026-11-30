// Aproximación de la vista previa: promedia 6x6 puntos del bloque (FFmpeg promedia todos).
vec4 effect(vec2 uv) {
  vec2 origin = floor(uv * u_size / u_block) * u_block;
  vec4 acc = vec4(0.0);
  for (int j = 0; j < 6; j++) for (int i = 0; i < 6; i++) acc += src((origin + (vec2(float(i), float(j)) + 0.5) / 6.0 * u_block) / u_size);
  return acc / 36.0;
}
