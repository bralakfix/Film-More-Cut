// Conversión de temperatura Kelvin a multiplicadores RGB según el algoritmo de Tanner Helland usado en vf_colortemperature.c de FFmpeg.
vec3 kelvinToRgb(float kelvin) {
  float t = clamp(kelvin, 1000.0, 40000.0) / 100.0;
  float r = t <= 66.0 ? 1.0 : clamp(329.698727446 * pow(t - 60.0, -0.1332047592) / 255.0, 0.0, 1.0);
  float g = t <= 66.0
    ? clamp((99.4708025861 * log(t) - 161.1195681661) / 255.0, 0.0, 1.0)
    : clamp(288.1221695283 * pow(t - 60.0, -0.0755148492) / 255.0, 0.0, 1.0);
  float b = t >= 66.0
    ? 1.0
    : (t <= 19.0 ? 0.0 : clamp((138.5177312231 * log(t - 10.0) - 305.0447927307) / 255.0, 0.0, 1.0));
  return vec3(r, g, b);
}
vec4 effect(vec2 uv) {
  vec4 s = src(uv);
  vec3 tinted = clamp(s.rgb * kelvinToRgb(u_temperature), 0.0, 1.0);
  return vec4(mix(s.rgb, tinted, u_mix), s.a);
}
