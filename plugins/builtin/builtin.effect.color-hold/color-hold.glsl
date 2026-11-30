// Conserva los píxeles cercanos a u_color (distancia euclídea RGB / sqrt(3)) y desatura el resto al promedio (R+G+B)/3,
// exactamente como do_colorhold_slice en vf_colorkey.c de FFmpeg.
vec4 effect(vec2 uv) {
  vec4 s = src(uv);
  float dist = distance(s.rgb, u_color) / sqrt(3.0);
  float keep = u_blend > 0.0001
    ? 1.0 - clamp((dist - u_similarity) / u_blend, 0.0, 1.0)
    : (dist <= u_similarity ? 1.0 : 0.0);
  float gray = (s.r + s.g + s.b) / 3.0;
  return vec4(mix(vec3(gray), s.rgb, keep), s.a);
}
