# ADR-0017 · Editor apto para equipos básicos

Fecha: 2026-11-03 · Estado: aceptada (decisiones del usuario del 2026-11-03); implementación pendiente, repartida con Antigravity en TAREAS-ANTIGRAVITY.

## Contexto

El editor se desarrolló y midió en un Ryzen 5 2600 con GTX 1080 y 16 GB. Al revisarlo para un PC corriente (2026-11-03) salieron estos problemas:

| Qué | Hoy | Problema en un PC sin NVIDIA |
|---|---|---|
| Instalador | 1 344 MB; 3,1 GB instalado | **2 GB** son DLL de NVIDIA (`site-packages/nvidia`), que no sirven sin una tarjeta NVIDIA |
| IA de texto (comentarios, versiones, ortografía, traducción) | llama.cpp con CUDA 12 y Qwen3-8B | Sin NVIDIA no funciona |
| Exportar por hardware | Solo NVENC | No usa Intel Quick Sync ni AMD AMF, que tienen casi todos los portátiles |
| Transcripción por CPU | large-v3-turbo a 0,86× tiempo real; small a 2,9× | El modelo por defecto en CPU tarda más que el audio |
| Cola de trabajos | 2 trabajos pesados a la vez, fijo | Con 4 hilos y 8 GB, dos exportaciones a la vez saturan el equipo |
| Proxys de edición | 540p fijo | Pesados para una gráfica integrada |

## Decisiones

1. **Equipo base:** 4 núcleos, 8 GB de RAM, gráfica integrada Intel o AMD y Windows 10 de 64 bits. Corresponde a un Intel Core de 6.ª generación o un Ryzen 3. Todo debe funcionar en él; la IA puede ir más lenta, pero no desaparecer.
2. **Perfil de equipo automático.** Al arrancar se detectan los núcleos, la RAM, las instrucciones AVX2, las GPU (fabricante y VRAM) y el disco libre. Con eso el equipo se clasifica en **básico, medio o alto**, y se ajustan los valores por defecto: trabajos pesados a la vez, hilos de FFmpeg, altura del proxy, modelo de voz, modelo de lenguaje, códec de exportación y calidad de la vista previa. Se muestra en la app y se puede cambiar a mano.

   Umbrales iniciales, que se ajustarán con las mediciones de A8:

   | Perfil | Condición |
   |---|---|
   | **básico** | menos de 8 hilos lógicos, **o** menos de 12 GB de RAM, **o** sin GPU dedicada |
   | **alto** | 8 o más hilos, 16 GB o más, **y** GPU dedicada con 6 GB de VRAM o más |
   | **medio** | el resto |

   Sin AVX2, la IA por CPU se marca como no disponible, se indica el motivo y no se intenta ejecutar.
3. **Paquete NVIDIA aparte.** El instalador base no lleva las DLL de CUDA. Si se detecta una tarjeta NVIDIA, la app ofrece descargarlas una vez, con su tamaño exacto y su licencia, como los modelos. Sin ellas todo funciona por CPU.
4. **IA de texto sin NVIDIA:** llama.cpp para CPU (AVX2) y para Vulkan (gráficas AMD e Intel), más un modelo pequeño en español.
   - Antes de descargar nada se presentan al usuario el tamaño exacto, la licencia y el origen.
   - Con NVIDIA se sigue usando CUDA.
5. **Exportación por hardware en Intel y AMD** (`h264_qsv`, `h264_amf` y sus HEVC). Solo se ofrecen si una codificación de prueba funciona en ese equipo; si no, se exporta por CPU.

## Cómo se comprobará

No hay un PC básico disponible: se **simula** en el equipo de desarrollo. Los resultados se marcarán siempre como simulados.
- 4 hilos con afinidad de CPU.
- GPU oculta (`CUDA_VISIBLE_DEVICES=-1` y sin NVENC).
- Medición de la memoria pico.

Antes de dar el objetivo por cumplido hace falta probar en un equipo básico real, si el usuario puede.

## Consecuencias

- El instalador base pasará a ocupar aproximadamente 2 GB menos instalado (cifra por medir).
- En un equipo con NVIDIA hay una descarga más la primera vez.
- Se añaden un motor y un modelo de lenguaje que hay que mantener, con sus pruebas.
- Los valores por defecto dejan de ser fijos: cada prueba de rendimiento debe anotar el perfil de equipo con que se midió.
