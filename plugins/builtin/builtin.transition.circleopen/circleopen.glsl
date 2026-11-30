// Transición circleopen de vf_xfade.c: smoothstep sobre la distancia en píxeles normalizada por la semidiagonal más z = (0.5 - progress) * 3.
vec4 transition(vec2 uv) {
  vec2 sw = floor(u_size * 0.5);
  vec2 px = floor(uv * u_size) - sw;
  float r = length(px) / max(length(sw), 1.0);
  float z = ((1.0 - u_progress) - 0.5) * 3.0;
  float s = smoothstep(0.0, 1.0, r + z);
  return mix(B(uv), A(uv), s);
}
