// Disolución pseudoaleatoria con la misma semilla que dissolve_transition en vf_xfade.c de FFmpeg:
// fract(sin(x * 12.9898 + y * 78.233) * 43758.5453).
// Marcada como «approximate» porque la precisión de sin() en GPU difiere en los últimos bits respecto a sinf() en CPU y el submuestreo 4:2:0 promedia píxeles vecinos.
vec4 transition(vec2 uv) {
  vec2 px = floor(uv * u_size);
  float h = fract(sin(dot(px, vec2(12.9898, 78.233))) * 43758.5453);
  return h < u_progress ? B(uv) : A(uv);
}
