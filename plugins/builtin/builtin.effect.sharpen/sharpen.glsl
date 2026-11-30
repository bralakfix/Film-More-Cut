// Aproximación de la vista previa: máscara de enfoque con desenfoque de caja 5x5 sobre RGB.
vec4 effect(vec2 uv) {
  vec4 c = src(uv);
  vec3 blur = vec3(0.0);
  for (int j = -2; j <= 2; j++) for (int i = -2; i <= 2; i++) blur += src(uv + vec2(float(i), float(j)) / u_size).rgb;
  blur /= 25.0;
  return vec4(clamp(c.rgb + (c.rgb - blur) * u_amount, 0.0, 1.0), c.a);
}
