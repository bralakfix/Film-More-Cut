// Aproximación de la vista previa: 9x9 muestras con separación proporcional a sigma.
vec4 effect(vec2 uv) {
  float step_px = max(1.0, u_amount / 2.0);
  float sigma = max(0.0001, u_amount / step_px);
  vec4 acc = vec4(0.0);
  float wsum = 0.0;
  for (int j = -4; j <= 4; j++) {
    for (int i = -4; i <= 4; i++) {
      float w = exp(-float(i * i + j * j) / (2.0 * sigma * sigma));
      acc += w * src(uv + vec2(float(i), float(j)) * step_px / u_size);
      wsum += w;
    }
  }
  return acc / wsum;
}
