// Contrato: A(uv) y B(uv) leen los clips que salen y entran; u_progress va de 0 a 1; u_size es el tamaño en píxeles.

vec4 transition(vec2 uv) {
  float W = u_size.x;
  float H = u_size.y;
  float x = floor(uv.x * W);
  float y = floor(uv.y * H);
  float zx = floor(W * u_progress);
  float zy = floor(H * u_progress);
  return (x > W - zx) ? B(uv) : A(uv);
}
