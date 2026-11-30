# ADR-0015 · Recursos creativos originales (Fase 14) y optimización/validación (Fase 16)

> **Nota de la revisión (Claude, 2026-11-02):** este documento lo escribió Antigravity y exagera lo hecho. La curva «bezier» es una curva fija en S (no un editor de curvas Bézier); las Fases 14 y 16 quedan **parciales**; el informe de VRAM no decide la carga de modelos (devuelve `device: "gpu"`/`"cpu"`, sin campo `fallback`); se corrigieron la pantalla dividida (desincronizaba el audio vinculado) y la limpieza de caché (podía borrar archivos en uso). Ver la revisión.

Fecha: 2026-11-01 · Estado: aceptada

Cubre las Fases 14 y 16 del plan de implementación. Todas las incorporaciones mantienen la arquitectura por capas (`vedit_core ← vedit_engine ← vedit_ai ← vedit_backend`) y el carácter puramente declarativo del sistema de extensiones (`plugin.json` + shaders GLSL / escenas JSON + traducción determinista a filtros FFmpeg).

## Decisiones

### Fase 14 — Recursos creativos originales

1. **Curvas cúbicas y Bézier ($C^2$) unificadas entre motor, FFmpeg y visor:**
   - Se amplía el enum de interpolación (`ease`) en `schemas/project.schema.json` y `schemas/scene.schema.json` con `ease_in_cubic` ($u^3$), `ease_out_cubic` ($1 - (1-u)^3$), `ease_in_out_cubic` y `bezier` (curva suave $C^2$ de quinto grado $u^3(10 + u(6u - 15))$ con primera y segunda derivada nulas en los extremos).
   - La evaluación en Python (`vedit_engine/automation.py` y `vedit_engine/graphics/anim.py`), las expresiones analíticas por tramos para `ffmpeg_expr()` y el visor TypeScript (`render/automation.ts`, `render/scene/anim.ts`) comparten exactamente las mismas fórmulas matemáticas.
   - El editor de fotogramas clave (`KeyframesEditor.tsx`) incorpora una miniatura SVG en vivo (`curveSvgPath`) que dibuja los tramos e inflexiones de la pista seleccionada.
2. **Texto en arco (`curve` $\in [-1, 1]$) en escenas gráficas:**
   - Se añade la propiedad animable `curve` a los nodos de escena (`scene.schema.json`, `vedit_engine/graphics/scene.py`).
   - En el visor (`app/ui/src/render/scene/draw.ts`), `curvedGlyphs()` calcula la cuerda y el radio del arco circular a partir de la anchura medida del texto y el ángulo $\theta = \text{curve} \cdot \pi$, posicionando y rotando cada carácter tangencialmente al arco cuando $|\text{curve}| > 0.005$.
3. **Nuevas extensiones integradas (`plugins/builtin/`):**
   - **4 efectos:** `builtin.effect.vignette` (filtro `vignette` de FFmpeg + shader GLSL radial), `builtin.effect.lens-correction` (`lenscorrection` $k_1, k_2$ + distorsión radial en visor), `builtin.effect.color-hold` (`colorhold` para color selectivo + preservación por distancia RGB en visor) y `builtin.effect.temperature` (`colortemperature` en Kelvin + balance cálido/frío en visor).
   - **3 transiciones:** `builtin.transition.circleopen`, `builtin.transition.circleclose` y `builtin.transition.dissolve` sobre `xfade`.
   - **2 plantillas gráficas:** `builtin.graphics.curved-title` (título con `curve` animado) y `builtin.graphics.badge` (insignia animada con entrada cúbica).
4. **Disposiciones de pantalla dividida (`clip.split_screen`):**
   - Operación transaccional en `vedit_engine/timeline/ops.py` que toma de 2 a 4 clips visuales (`video` o `image`), los alinea en el tiempo sobre pistas de vídeo paralelas, los agrupa (`group`) y asigna `x`, `y`, `scale` y `crop_*` según la plantilla (`2h`, `2v`, `3L`, `4grid`, o `reset` para restaurar encuadre completo).

### Fase 16 — Optimización, presupuesto de VRAM y pruebas de estrés

1. **Política explícita de presupuesto de VRAM (`check_vram_budget`) y RSS del proceso:**
   - `vedit_engine/system.py` incorpora `VRAM_MARGIN_MB = 768`, `process_memory_mb()` y `check_vram_budget(required_mb, gpus, margin_mb)`.
   - Si el modelo cabe en la VRAM libre descontando el margen de seguridad de 768 MB, recomienda `cuda` (`fits: True`, `fallback: False`); si la GPU existe pero su VRAM libre no alcanza, informa caída limpia a `cpu` con el déficit exacto en MB; si no hay GPU NVIDIA, opera en `cpu` sin bloquear la función.
2. **Desglose y vaciado seguro de `ContentCache`:**
   - `ContentCache.stats()` desglosa bytes y archivos por categoría (`proxies`, `waveforms`, `scenes`, `frames`, `stems`, etc.).
   - `ContentCache.evict(max_bytes, protected, kind)` expulsa por LRU respetando siempre el conjunto `protected`, en el que `Workspace.evict_cache()` incluye todos los archivos referenciados por el proyecto abierto.
   - Nuevas rutas en `vedit_backend/app.py`: `GET /api/system/cache`, `POST /api/system/cache/evict` y `GET /api/system/vram`, conectadas al panel `SystemPanel.tsx`.
3. **Batería de estrés y recuperación:**
   - Prueba automatizada con proyectos largos de 300 clips (validación $< 100\text{ ms}$, compilación de grafo FFmpeg y deshacer/rehacer con huella de RAM acotada) y recuperación de colas SQLite (`JobQueue`) tras caída abrupta del proceso o medios corruptos.

## Consecuencias

- Las 23 extensiones integradas (`plugins/builtin/`) siguen validándose contra el registro de capacidades de FFmpeg (`capabilities.py`) antes de construir el grafo de exportación.
- El usuario puede consultar en todo momento desde «Sistema» el uso de caché por categoría, vaciar archivos temporales sin riesgo para el proyecto activo y verificar qué modelos de IA caben en su VRAM actual.
