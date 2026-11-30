// Distorsión radial cuadrática (k1) y cuártica (k2) normalizada por la semidiagonal en píxeles (idéntica a vf_lenscorrection de FFmpeg).
// Marcado como «approximate» porque el visor interpola bilinealmente en WebGL mientras que FFmpeg usa vecino más cercano en planos YUV420P.
vec4 effect(vec2 uv) {
  vec2 d = uv - vec2(0.5);
  vec2 px = d * u_size;
  vec2 half_size = 0.5 * u_size;
  float r2 = dot(px, px) / max(dot(half_size, half_size), 1.0);
  float factor = 1.0 + u_k1 * r2 + u_k2 * r2 * r2;
  vec2 p = vec2(0.5) + d * factor;
  if (p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) {
    return vec4(0.0, 0.0, 0.0, src(uv).a);
  }
  return src(p);
}
