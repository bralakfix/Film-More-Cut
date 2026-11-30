// Contrato: A(uv) y B(uv) leen los clips que salen y entran; u_progress va de 0 a 1; u_size es el tamaño en píxeles.
vec4 transition(vec2 uv) { return mix(A(uv), B(uv), u_progress); }
