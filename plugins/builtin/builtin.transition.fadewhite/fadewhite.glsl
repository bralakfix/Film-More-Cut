// Contrato: A(uv) y B(uv) leen los clips que salen y entran; u_progress va de 0 a 1; u_size es el tamaño en píxeles.

// Curvas medidas de FFmpeg (21 puntos, progreso de 0 a 1): peso de A, peso de B y constante (0–1).
const float WA[21] = float[21](1.0000, 0.7880, 0.4108, 0.0745, 0.0000, 0.0000, -0.0008, -0.0001, -0.0009, -0.0003, -0.0004, -0.0002, -0.0000, -0.0000, 0.0001, -0.0000, 0.0000, 0.0001, 0.0002, 0.0002, 0.0000);
const float WB[21] = float[21](0.0000, 0.0003, 0.0028, 0.0048, 0.0000, 0.0000, 0.0283, 0.0954, 0.1676, 0.2463, 0.3282, 0.4128, 0.5000, 0.5853, 0.6664, 0.7384, 0.7973, 0.8474, 0.8967, 0.9473, 1.0000);
const float KK[21] = float[21](0.0000, 0.2131, 0.5909, 0.9260, 1.0000, 1.0000, 0.9813, 0.9301, 0.8686, 0.7942, 0.7124, 0.6245, 0.5333, 0.4419, 0.3545, 0.2770, 0.2143, 0.1592, 0.1052, 0.0507, 0.0000);
float tab(float t[21], float p) {
  float x = clamp(p, 0.0, 1.0) * 20.0;
  int i = int(min(floor(x), 19.0));
  return mix(t[i], t[i + 1], x - float(i));
}
vec4 transition(vec2 uv) {
  float p = u_progress;
  return vec4(clamp(tab(WA, p) * A(uv).rgb + tab(WB, p) * B(uv).rgb + tab(KK, p), 0.0, 1.0), 1.0);
}
