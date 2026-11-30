vec4 effect(vec2 uv) { vec4 s = src(uv); return vec4(1.0 - s.rgb, s.a); }
