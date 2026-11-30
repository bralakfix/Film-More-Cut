# Memoria de estilo, perfiles y comentarios con IA

Guía para usar y editar a mano lo que el editor aprende de ti. Decisiones de diseño: [adr/0006](adr/0006-feedback-perfiles-y-memoria.md).

## Comentarios que la IA convierte en cambios

1. Reproduce, detente donde quieras y escribe el cambio en **Comentarios** («Baja la música», «Quita esta frase», «Pon un título con "Gran estreno"»). Elige el tipo si quieres afinar la lectura. Un comentario por cambio funciona mejor.
2. **Interpretar pendientes:** las reglas en español entienden al instante lo habitual; lo demás lo lee el modelo de lenguaje local (si está instalado y marcas la casilla). **No cambia nada del proyecto.**
3. Cada propuesta muestra qué entendió (y con qué seguridad), qué cambiaría, cuánto dura el montaje antes y después, y avisos: **Destructivo**, **Varias pistas**, **Ambiguo**. Con **Ajustar** cambias el tipo de cambio o sus números y se recalcula.
4. Si la propuesta pide confirmación, marca «Confirmo este cambio» (se leen los motivos). Sin confirmar no se puede aplicar.
5. **Vista previa** genera un video de baja resolución con el cambio (aparece en Tareas y en Exportar). **Aplicar** una o varias («En el lote» → **Aplicar lote**): es **un solo paso**; el comentario pasa a «Aceptado» con el resultado. **Revertir** (o «Deshacer») lo devuelve todo, comentarios incluidos. Revertir solo está disponible si es lo último que hiciste.

## Perfiles de edición

Pestaña **Perfil**. Hay 10 incluidos (entrevista, tutorial, vlog, reels, presentación, gameplay, documental, corporativo, clase, noticias). Al aplicar uno se guarda una **copia en el proyecto**: si luego cambias el perfil, ese proyecto no se mueve. Puedes ajustar la copia del proyecto (queda «Editado»), restaurarla, o guardarla como **tu propio perfil**. Los tuyos están en `config/editing-profiles/user/*.json` (mismo formato que los incluidos; esquema en `schemas/editing-profile.schema.json`).

## Memoria

Pestaña **Memoria**: ajustes que valen ahora (y de dónde salen), tus reglas, las propuestas por aprobar y los archivos que no se pudieron leer.

### Ámbitos (de más a menos prioridad)
| Ámbito | Carpeta | Vale para |
|---|---|---|
| Solo esta vez | `memory/once/` | Cualquier proyecto (o el de su `scope_key`); se gasta al aplicar un lote |
| Proyecto | `memory/projects/<id-del-proyecto>/` | Ese proyecto |
| *(perfil aplicado al proyecto)* | — | Los valores del perfil de ese proyecto |
| Canal o tipo de video | `memory/channels/<canal>/` | Proyectos con ese canal (campo «Canal o tipo de video» de la pestaña Perfil) |
| Experimental | `memory/experimental/` | Solo si activas «reglas experimentales» |
| Global | `memory/global/` | Todo |

Los ajustes de lista (muletillas que se conservan, gráficos que no se proponen) se **suman** entre ámbitos.

### Cómo aprende
Cuando haces tres veces la misma corrección (rechazas quitar una muletilla, rechazas un tipo de gráfico, eliges otra bajada de la música, otra sonoridad, otro nivel de edición o pausa mínima, otro estilo o posición de subtítulos) aparece una **propuesta**. **Nunca se activa sola:** eliges dónde debe valer (todos los proyectos, este canal, este proyecto o a prueba) y pulsas Activar, o «No, gracias» (no se vuelve a proponer). Puedes borrarla, desactivarla o editarla cuando quieras.

### Editar a mano
Cada regla es un archivo `r-xxxxxxxx.md`. Ejemplo:

```
---
id: r-1a2b3c4d
scope: global
status: active
kind: setting
key: audio.duck_db
value: -18
source: user
created: "2026-10-22T10:00:00+00:00"
updated: "2026-10-22T10:00:00+00:00"
---
# Bajar más la música bajo la voz

Mis videos llevan música fuerte; con −14 dB se me tapa la voz.
```

- `scope`: `global`, `channel`, `project`, `once` o `experimental` (los dos primeros necesitan `scope_key`: el canal o el id del proyecto). El archivo debe estar en la carpeta de su ámbito y llamarse como su `id`.
- `status`: `active`, `proposed`, `disabled`, `used` o `rejected`. Solo `active` cuenta.
- `kind: setting` lleva `key` y `value` (JSON). `kind: instruction` lleva su texto debajo del título (máx. 600 caracteres) y se le pasa al modelo de lenguaje al interpretar comentarios.
- Los cambios se detectan solos (tamaño o fecha del archivo). Si un archivo está mal, la pestaña Memoria lo lista con el motivo y el resto sigue funcionando. Borrar el archivo borra la regla.

### Ajustes disponibles (`key`)
| Clave | Valor |
|---|---|
| `analysis.preset` | `conservative`, `balanced`, `tight` |
| `analysis.min_pause_s` | 0,2 a 5 |
| `analysis.keep_pause_s` | 0,05 a 2 |
| `analysis.keep_fillers` | lista: `vacilación`, `ah`, `este`, `o sea`, `pues`, `bueno`, `coletilla` |
| `audio.duck_db` | −40 a −3 |
| `audio.loudness_lufs` | −40 a −5 |
| `captions.preset` | id de un estilo de subtítulos (p. ej. `clasico`) |
| `captions.position` | `bottom`, `middle`, `top` |
| `graphics.disabled_kinds` | lista: `number`, `steps`, `compare`, `intro`, `definition`, `highlight` |
| `feedback.confirm_destructive_over_s` | 0 a 60 |

Las reglas no se guardan en Git (datos tuyos): `memory/**` y `config/editing-profiles/user/` están en `.gitignore`.
