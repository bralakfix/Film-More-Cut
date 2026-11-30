// Distancia entre los colores en el plano de crominancia (BT.709, rango limitado), como el filtro de FFmpeg.
vec2 chroma(vec3 c) {
  float y = dot(c, vec3(0.2126, 0.7152, 0.0722));
  return 128.0 + 224.0 * vec2((c.b - y) / 1.8556, (c.r - y) / 1.5748);
}
vec4 effect(vec2 uv) {
  vec4 s = src(uv);
  float diff = length(chroma(s.rgb) - chroma(u_key)) / 255.0;
  float a = u_blend > 0.0001 ? clamp((diff - u_similarity) / u_blend, 0.0, 1.0) : (diff > u_similarity ? 1.0 : 0.0);
  return vec4(s.rgb, s.a * a);
}
