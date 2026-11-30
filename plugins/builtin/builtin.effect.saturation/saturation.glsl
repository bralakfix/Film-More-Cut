vec4 effect(vec2 uv) { vec4 s = src(uv); float y = dot(s.rgb, vec3(0.2126, 0.7152, 0.0722)); return vec4(clamp(mix(vec3(y), s.rgb, u_amount), 0.0, 1.0), s.a); }
