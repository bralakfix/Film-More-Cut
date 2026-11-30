// Contrato: A(uv) y B(uv) leen los clips que salen y entran; u_progress va de 0 a 1; u_size es el tamaño en píxeles.

// Curvas medidas de FFmpeg (21 puntos, progreso de 0 a 1): peso de A, peso de B y constante (0–1).
const float WA[21] = float[21](1.0000, 0.7765, 0.4029, 0.0640, 0.0000, 0.0000, 0.0003, 0.0005, 0.0017, 0.0027, 0.0033, 0.0033, 0.0030, 0.0027, 0.0022, 0.0020, 0.0017, 0.0015, 0.0012, 0.0010, 0.0000);
const float WB[21] = float[21](0.0000, -0.0001, 0.0038, 0.0081, 0.0000, 0.0000, 0.0077, 0.0472, 0.1077, 0.1813, 0.2638, 0.3532, 0.4462, 0.5385, 0.6266, 0.7059, 0.7714, 0.8257, 0.8805, 0.9356, 1.0000);
const float KK[21] = float[21](0.0000, 0.0019, -0.0010, -0.0020, 0.0000, 0.0000, -0.0006, -0.0021, -0.0039, -0.0050, -0.0056, -0.0054, -0.0049, -0.0044, -0.0034, -0.0028, -0.0022, -0.0017, -0.0010, -0.0005, 0.0000);
float tab(float t[21], float p) {
  float x = clamp(p, 0.0, 1.0) * 20.0;
  int i = int(min(floor(x), 19.0));
  return mix(t[i], t[i + 1], x - float(i));
}
vec4 transition(vec2 uv) {
  float p = u_progress;
  return vec4(clamp(tab(WA, p) * A(uv).rgb + tab(WB, p) * B(uv).rgb + tab(KK, p), 0.0, 1.0), 1.0);
}
