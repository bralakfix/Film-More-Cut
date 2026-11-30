# ADR-0002 · Subtítulos automáticos y gestor de modelos (Fase 3)

Fecha: 2026-10-21 · Estado: aceptada

## Decisiones

1. **La transcripción vive en un subproceso aislado** (`python -m vedit_ai.asr.worker spec.json`, eventos en líneas JSON). La VRAM se libera al terminar, cancelar mata el proceso y un fallo de CUDA no tumba el backend. Se midió: la VRAM vuelve al nivel anterior al salir.
2. **faster-whisper (CTranslate2) con CUDA 12 por ruedas de pip** (`nvidia-cublas-cu12`, `nvidia-cudnn-cu12`), sin instalar el CUDA Toolkit. `prepare_cuda_dlls()` añade las DLL al proceso hijo.
3. **Precisión por defecto: `int8_float32` en GPU e `int8` en CPU.** La GTX 1080 (Pascal) no admite `float16` en CTranslate2; `int8_float32` es la opción rápida compatible.
4. **Los subtítulos pertenecen al medio, no a la línea de tiempo.** Un conjunto de subtítulos guarda segmentos con palabras en tiempo de origen (flicks). Al editar el montaje se proyectan por los clips (`project_cues`), de modo que cortar, mover o eliminar material mueve los subtítulos sin retranscribir. Las palabras cortadas por un borde de clip se marcan (`cut_words`).
5. **Editar el texto o los tiempos es una operación de edición normal** (parche JSON con inverso, validación semántica en cada cambio). Deshacer funciona igual que en la línea de tiempo.
6. **Una sola representación visual: ASS.** La exportación grabada y la vista previa (JASSUB, libass compilado a WebAssembly, modo canvas) generan el mismo ASS, así que lo que se ve es lo que se graba. Los modos convencional, resaltado (karaoke con `\kf`) y palabra a palabra son variantes del generador. Las fuentes se sirven desde `assets/fonts` (solo OFL/Apache, verificadas).
7. **Salidas:** subtítulos grabados (filtro `ass`), pista `mov_text` seleccionable en MP4, y SRT/VTT/ASS aparte. La pista seleccionable en MKV no se ofrece todavía.
8. **El validador solo informa; corregir es una acción explícita** (`captions.autofix`), reversible con deshacer. En modo palabra a palabra no se aplica el límite de longitud del texto completo.
9. **Calidad frente a alucinaciones:** filtro VAD, `condition_on_previous_text=False`, lista negra de frases típicas de alucinación y marca `uncertain` en palabras con probabilidad < 0,5 o en segmentos dudosos. Silencio y ruido no generan texto.
10. **Gestor de modelos con catálogo fijado** (`config/models.json`): repositorio, revisión (40 hex) y tamaño + SHA-256 por archivo, generado por `scripts/pin_models.py`. Una descarga exige `accept_license` y los bytes exactos que se mostraron (`accept_bytes`); se reanuda con `Range`, se verifica y se puede desinstalar. Ningún modelo se descarga sin autorización explícita.
11. **Perfil es-MX = idioma `es` + prompt inicial.** Whisper no distingue variantes regionales; el prompt ayuda con nombres y vocabulario habitual.
12. **(Añadida el 2026-10-27) El estilo se adapta al lienzo.** El tamaño es un % del lado corto, no de la altura, y los caracteres por línea se limitan a lo que cabe entre los márgenes (`fit_style`). Lo usan igual el ASS, el validador, «Corregir» y la segmentación. Motivo: en un proyecto vertical, la letra salía 1,78 veces más grande y las líneas se salían del vídeo. Además, el trabajador de JASSUB crea sus lienzos sin `desynchronized`: con esa opción, en Windows con GPU, el vídeo de debajo se veía en negro (ver ESTADO_MODULOS, 2026-10-27).

## Limitaciones conocidas

- Pruebas con voz sintética es-MX (SAPI «Sabina»): da un WER medible pero no sustituye a voz humana con acento, reverberación o varias voces. Hay que probar con grabaciones reales.
- Diarización (varios hablantes) planificada, no implementada.
- Los subtítulos solo se ven cuando el medio está en la línea de tiempo.
- El ancho de texto del validador (área segura) es una estimación por proporciones de fuente, no una medición con la fuente real.
- Las licencias de JASSUB y sus dependencias (LGPL/MIT/otras) son mixtas; uso personal. Revisar antes de distribuir.
