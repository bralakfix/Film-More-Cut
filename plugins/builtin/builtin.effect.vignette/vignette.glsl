// Viñeta cos^4(angle · d) con distancia en píxeles respecto a la semidiagonal (idéntica a vf_vignette de FFmpeg).
// Marcado como «approximate» en el manifiesto porque FFmpeg convierte internamente YUV420P↔RGB24 con matriz por defecto.
vec4 effect(vec2 uv) {
  vec4 s = src(uv);
  vec2 px = (uv - vec2(0.5)) * u_size;
  float r = length(px) / max(0.5 * length(u_size), 1.0);
  float c = cos(clamp(r * u_angle, 0.0, 1.5707963));
  float f = c * c * c * c;
  return vec4(s.rgb * f, s.a);
}
