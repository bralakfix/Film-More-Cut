// Aproximación de la vista previa: ruido de luminancia fijo (la exportación cambia el grano en cada fotograma).
float grain_hash(vec2 p) {
  return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453);
}
vec4 effect(vec2 uv) {
  vec4 s = src(uv);
  float n = (grain_hash(floor(uv * u_size)) - 0.5) * 2.0 * u_amount / 255.0;
  return vec4(clamp(s.rgb + n, 0.0, 1.0), s.a);
}
