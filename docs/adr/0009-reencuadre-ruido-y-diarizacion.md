# ADR-0009 · Reencuadre por caras, ruido por modelo y diarización (Fase 9b)

Fecha: 2026-10-22 · Estado: aceptada

En la Fase 9 se dejaron fuera, por decisión del usuario, las funciones que necesitaban un modelo. Después pidió tres de ellas —reencuadre por caras, reducción de ruido por modelo y diarización— «informando del tamaño y la licencia exactos antes de descargar cada modelo». Se informó (y se verificó contra las fuentes oficiales) antes de descargar; todo se baja con el gestor de modelos, fijado por SHA-256. VLM, generación de imágenes y alineación forzada siguen pendientes.

## Modelos

| Modelo | Archivo / versión | Tamaño | Licencia |
|---|---|---|---|
| YuNet | `face_detection_yunet_2023mar.onnx`, OpenCV Zoo, commit `f12e127` | 232 589 B | MIT (© Shiqi Yu) |
| DeepFilterNet3 | `deep-filter-0.5.6-x86_64-pc-windows-msvc.exe` (release v0.5.6; lleva el modelo dentro) | 26 912 256 B | MIT o Apache-2.0 (a elección; ambas en el repositorio) |
| Diarización | `sherpa-onnx-pyannote-segmentation-3-0.tar.bz2` + `3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx` | 6 958 444 + 28 281 164 B | MIT (pyannote 3.0) + Apache-2.0 (3D-Speaker; confirmado en ModelScope) |
| Paquetes | `sherpa-onnx` 1.13.8 + `sherpa-onnx-core` 1.13.8 (rueda cp312 win_amd64) | 2,2 + 16,9 MB | Apache-2.0 |

## Decisiones

1. **DeepFilterNet3 como ejecutable (`deep-filter`), no como ONNX.** El modelo ONNX exige reimplementar en NumPy toda la cadena de señal (STFT de 960/480 a 48 kHz, bandas ERB, filtrado profundo); es mucho código propio sin forma de comprobarlo contra la referencia. El ejecutable oficial ya lo hace, lleva el modelo, y se verifica por SHA-256 como cualquier otro archivo del catálogo. Se ejecuta con `-D` (compensa el retardo del modelo: medido 0,0 ms de desfase) y `-a` (límite de atenuación: suave 12 dB, media 24, máxima sin límite).
2. **El audio limpio es un medio derivado, no un filtro.** Un filtro de FFmpeg no puede llamar a un modelo. Se procesa el audio ENTERO del medio (así `source_in` vale igual y recortar el clip después no obliga a recalcular), se guarda en `denoised\` del proyecto como un medio de audio (`origin: ai_generated`, `denoised_from`, `denoise`) y el clip lo usa con el parámetro `audio_from`. La operación `audio.denoise_model` añade el medio y fija el parámetro en UNA operación deshacible; el exportador lee la imagen del original y el audio del limpio con el mismo `-ss`/`-t`. Validación: `audio_from` debe ser un medio de audio cuyo `denoised_from` sea el medio del clip. Quitar un medio quita su limpio; el limpio no se puede quitar mientras un clip lo usa. La reproducción del editor no cambia (sigue con el original); se oye al exportar y en el A/B, que ya sabe usar el limpio.
3. **La transcripción y el resto del análisis usan SIEMPRE el audio original:** medido, con ruido muy fuerte (0 dB) DeepFilterNet3 distorsiona la voz y Whisper falla más (WER 0,13 frente a 0,07 sin filtrar).
4. **Reencuadre por caras = el zoom que ya existía.** YuNet (`cv2.FaceDetectorYN`, CPU, el modelo se lee como bytes porque OpenCV no abre rutas con tildes) detecta a 5 muestras por segundo sobre fotogramas de 640 px; las caras se enlazan en «personas» por cercanía (la más protagonista primero; los huecos de hasta 1,5 s se puentean; una persona vista en menos de 3 muestras es un falso positivo). La cámara virtual es `zoom` + keyframes de `focus_x`/`focus_y`: no hay un mecanismo nuevo en el exportador ni en la vista previa. El zoom «de relleno» hace que la imagen cubra el lienzo (3,19× para 16:9 → 9:16); el foco se ajusta para que la ventana no salga de la imagen; un salto de la cara > 22 % de la imagen se toma por un corte de plano (no se suaviza: keyframe «hold» y salto). Se suaviza (media móvil, 1 s) y se simplifica (Douglas-Peucker).
5. **Diarización con sherpa-onnx** (pyannote 3.0 + CAM++ + agrupación rápida): independiente del idioma, en CPU a 8× el tiempo real. Se puede dar el número de personas (más fiable) o un umbral. Los hablantes se numeran por tiempo de habla. El resultado vive en `diarization\<id>.json` (tiempo de origen) y etiquetar es UNA operación `captions.set` que escribe `speaker` en cada palabra (el campo ya existía en el esquema).
6. **Gestor de modelos:** tipos nuevos (`vision`, `denoise`, `diarization`), archivos TAR además de ZIP (mismo control de rutas; además se rechazan enlaces y archivos especiales), y una función de fijado para URLs directas (`DIRECT` en `scripts\pin_models.py`) que calcula el SHA-256 una vez y lo deja escrito en el catálogo.
7. **Hallazgos al medir, corregidos:** (a) el filtro `fps` de FFmpeg, al reducir el ritmo, se queda con el último fotograma de cada intervalo: las muestras llegaban ~0,07 s tarde (ahora `round=up`); (b) `afftdn` de la Fase 5 retrasaba el audio 24,9 ms (ahora compensado con `atrim`); (c) con el zoom de relleno la ventana seguía a la cara fuera de la imagen (31 filas negras de 640).

## Limitaciones conocidas
- Probado con caras DIBUJADAS y voces SINTÉTICAS (Windows), no con grabaciones de personas: las cifras de acierto no se pueden extrapolar. Dos voces femeninas parecidas se funden en una (77,9 %).
- Un clip solo sigue a una persona; no hay seguimiento de varias caras a la vez ni cambio de cámara según quién habla.
- El audio limpio ocupa ~700 MB por hora de audio estéreo en la carpeta del proyecto y tarda ~9 minutos por hora.
- Las etiquetas de hablante van en las palabras: editar el texto de un subtítulo crea palabras sin etiqueta.
