# ADR-0003 · Edición asistida por IA (Fase 4)

Fecha: 2026-10-21 · Estado: aceptada

## Decisiones

1. **La IA solo propone; el motor aplica.** El análisis produce un `EditPlan` (archivo JSON junto al proyecto, `plans/<id>.json`) con cambios `remove_range`, cada uno con motivo, confianza, categoría, referencia al tiempo de ORIGEN del medio y origen `ai_suggested`. Aplicarlo es una única operación `timeline.remove_ranges` del historial: un solo Ctrl+Z restaura el documento exacto (hay pruebas de propiedades de «deshacer restaura»).
2. **Detectores deterministas primero, modelo de lenguaje después.** Pausas, muletillas, repeticiones y falsos arranques los detectan reglas medibles sobre la transcripción y el audio (`vedit_ai.analysis`). El modelo de lenguaje **no inventa cortes**: solo da una segunda opinión sobre los hallazgos de confianza intermedia (y resume el texto). Su peso en la confianza final depende de la categoría (más en muletillas, que dependen del sentido; menos en repeticiones y falsos arranques, que tienen evidencia estructural).
3. **Transcripción literal.** Whisper tiende a omitir «eh», «mmm» y «este»; el análisis usa el perfil `es-MX-literal` (indicación inicial que pide transcribir muletillas), con caché propia.
4. **El audio confirma el silencio.** Las pausas se recortan solo dentro de zonas de silencio reales (`silencedetect`), independientes de los tiempos aproximados de Whisper (±0,1–0,3 s). Los bordes de los cortes de muletillas se llevan al silencio real más cercano para no dejar medio fonema.
5. **Ninguna pausa se elimina entera:** siempre queda una pausa natural (más larga entre frases). Las pausas tras una pregunta o unos puntos suspensivos se consideran expresivas y quedan «para revisar». Las pausas se calculan sobre lo que quedaría tras quitar las muletillas propuestas.
6. **Cortes sobre la rejilla de fotogramas y nunca dentro de una palabra que se conserva.** El validador (`plan_problems`) lo comprueba contra la transcripción, además del esquema, solapes, rangos y dependencias sin ciclos. Si el hueco entre palabras es menor que un fotograma, queda como mucho un resto de menos de un fotograma de la palabra quitada, nunca de una conservada.
7. **Revisión humana obligatoria.** Cada cambio se acepta o rechaza; el umbral de «revisar» (60 % por defecto) y tres niveles de ajuste son configurables. La interfaz permite filtrar por categoría y confianza, previsualizar el montaje saltando los cortes aceptados y renderizar una versión de revisión (540p) sin tocar el proyecto.
8. **Un solo modelo grande en la GPU a la vez (8 GB).** El análisis es un único trabajo que transcribe (subproceso) y, al terminar, arranca `llama-server` solo si hace falta; al acabar lo detiene y la VRAM vuelve a su nivel (probado con `nvidia-smi`). Capas en GPU según la VRAM libre; sin GPU, CPU.
9. **llama.cpp `llama-server` en localhost + salida con JSON Schema.** Binario independiente (sin PyTorch), build CUDA 12.4 (compatible con Pascal), versión fijada (b11641) y verificada por SHA-256; Qwen3-8B Q4_K_M (Apache-2.0). Se desactiva el modo «pensar» de Qwen3 y se restringe la salida con gramática. Se descargan con el mismo gestor de modelos (licencia y tamaño exactos autorizados), que ahora admite archivos ZIP verificados y descomprimidos.
10. **Sin red.** Nada del análisis sale del equipo; hay una prueba con las conexiones salientes bloqueadas.

## Limitaciones conocidas

- Las pruebas usan voz sintética con defectos construidos: miden que la lógica hace lo que dice, **no** la tasa de acierto con habla humana real (vacilaciones reales, ruido de fondo, reverberación, acentos).
- «Este» y «o sea» pueden ser parte del discurso; se resuelven con heurísticas y el modelo de lenguaje, y los casos dudosos quedan para revisión.
- Aplicar un plan corta TODAS las pistas en esos instantes (mantiene la sincronía audio/vídeo); una pista bloqueada lo impide.
- Los planes se calculan sobre la rejilla de fotogramas del proyecto (o la del vídeo si aún no está en la línea de tiempo).
- La IA no reordena, ni añade gráficos, ni cambia audio o color todavía (las operaciones `reorder`, `audio_adjust`, etc. del esquema están reservadas).
- La versión de revisión es un export normal (cola de trabajos); no hay reproducción en caliente del render.
- El modelo de lenguaje a 8B en la GTX 1080 va a ~25 tokens/s; resumir un vídeo largo tarda minutos.
