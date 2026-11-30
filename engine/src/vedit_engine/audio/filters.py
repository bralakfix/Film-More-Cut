"""Cadena de procesamiento de audio de un clip (M11): filtros de FFmpeg a partir de los parámetros del clip.

Orden fijo (el mismo en la exportación y en la comparación A/B): pasa-altos / pasa-bajos → zumbido (muescas) →
reducción de ruido → ecualizador de 3 bandas → ecualizador paramétrico → compresor → efecto de voz. Después van los
fundidos, el volumen, la panorámica y la automatización (render/plan.py).

El ecualizador paramétrico y la panorámica usan las mismas fórmulas que la reproducción del editor (Web Audio:
BiquadFilterNode y StereoPannerNode), así que se oyen igual al editar que al exportar.
Todos los parámetros son opcionales: sin ellos la cadena está vacía y el audio pasa intacto.
"""

from __future__ import annotations

import math

EQ_TYPES = ("peak", "lowshelf", "highshelf")  # campana, estante de graves, estante de agudos
EQ_MAX_BANDS = 6
EQ_FREQ = (20.0, 20000.0)
EQ_GAIN = (-18.0, 18.0)
EQ_Q = (0.1, 18.0)  # solo la campana; los estantes usan pendiente 1 (lo que hace Web Audio, que no admite otra)
# Efectos de voz (Fase 12): nombre → (etiqueta, filtros). Retardo medido con ráfagas de voz sintética: el cambio de tono
# (rubberband, que conserva la duración) mueve el comienzo de cada sílaba menos de 16 ms; el robot, 10 ms; los filtros
# de teléfono y radio, 0. El eco alarga el audio: la exportación lo recorta a la duración del clip.
VOICE_FX: dict[str, tuple[str, str]] = {
    "grave": ("Voz grave", "rubberband=pitch=0.7937:formant=preserved"),  # −4 semitonos, timbre natural
    "aguda": ("Voz aguda", "rubberband=pitch=1.2599:formant=preserved"),  # +4 semitonos
    "ardilla": ("Ardilla", "rubberband=pitch=1.4983:formant=shifted"),  # +7 semitonos, timbre de dibujo animado
    "monstruo": ("Monstruo", "rubberband=pitch=0.6674:formant=shifted"),  # −7 semitonos
    "robot": ("Robot", "afftfilt=real='hypot(re,im)':imag='0':win_size=1024:overlap=0.75"),  # fase fija: tono metálico
    "telefono": ("Teléfono", "highpass=f=300,highpass=f=300,lowpass=f=3400,lowpass=f=3400,acompressor=threshold=0.1:ratio=4"),
    "radio": ("Radio antigua", "highpass=f=200,lowpass=f=5000,acrusher=bits=8:mix=0.3"),
    "eco": ("Eco", "aecho=0.8:0.6:250|500:0.4|0.2"),
}
HUM_Q = 30  # selectividad de cada muesca (±1 Hz a 60 Hz)
AFFTDN_DELAY_S = 0.0249375  # retardo de afftdn (1197 muestras a 48 kHz)
DENOISE_FLOOR_DB = -45  # suelo de ruido asumido si el clip no trae el medido (`denoise_floor_db`)


def _db(db: float) -> float:
    return 10 ** (db / 20)


def _g(x: float) -> str:
    return f"{x:.6g}"


def has_processing(params: dict) -> bool:
    """¿Hay algún procesamiento de audio activo (más allá de volumen y fundidos)?"""
    return bool(clip_chain(params))


def clip_chain(params: dict) -> list[str]:
    """Filtros de FFmpeg del procesamiento de un clip, en orden. Lista vacía si no hay nada activo."""
    f: list[str] = []
    hp, lp = params.get("highpass_hz", 0), params.get("lowpass_hz", 0)
    if hp:
        f.append(f"highpass=f={_g(hp)}")
    if lp:
        f.append(f"lowpass=f={_g(lp)}")
    hum = params.get("hum_hz", 0)
    if hum:
        for k in range(1, int(params.get("hum_harmonics", 3)) + 1):
            f.append(f"bandreject=f={_g(hum * k)}:width_type=q:w={HUM_Q}")
    nr = params.get("denoise_db", 0)
    if nr:
        # `nf` debe ser el nivel de ruido real del clip (se mide al activar la función); con `tn=1` (seguimiento
        # automático) afftdn reduce unos 10 dB menos en ruido estacionario.
        floor = params.get("denoise_floor_db", DENOISE_FLOOR_DB)
        f.append(f"afftdn=nr={_g(nr)}:nf={_g(floor)}")
        # afftdn retrasa el audio 1197 muestras a 48 kHz (24,94 ms, medido por correlación): se recorta ese retardo y
        # se rellena el final para que la voz siga sincronizada con la imagen.
        f += [f"atrim=start={AFFTDN_DELAY_S}", "asetpts=PTS-STARTPTS", f"apad=pad_dur={AFFTDN_DELAY_S}"]
    low, mid, high = params.get("eq_low_db", 0), params.get("eq_mid_db", 0), params.get("eq_high_db", 0)
    if low:
        f.append(f"bass=g={_g(low)}:f=120:width_type=q:w=0.7")
    if mid:
        f.append(f"equalizer=f=1500:width_type=q:w=0.8:g={_g(mid)}")
    if high:
        f.append(f"treble=g={_g(high)}:f=6000:width_type=q:w=0.7")
    for band in params.get("eq_bands") or ():
        if not band["gain"]:
            continue
        if band["type"] == "peak":
            f.append(f"equalizer=f={_g(band['freq'])}:t=q:w={_g(band['q'])}:g={_g(band['gain'])}")
        else:
            f.append(f"{band['type']}=f={_g(band['freq'])}:t=s:w=1:g={_g(band['gain'])}")
    ratio = params.get("comp_ratio", 1)
    if ratio and ratio > 1:
        f.append(
            "acompressor="
            f"threshold={_g(_db(params.get('comp_threshold_db', -18)))}:ratio={_g(ratio)}:"
            f"attack={_g(params.get('comp_attack_ms', 20))}:release={_g(params.get('comp_release_ms', 250))}:"
            f"makeup={_g(_db(params.get('comp_makeup_db', 0)))}:knee=2.8"
        )
    if params.get("voice_fx"):
        f.append(VOICE_FX[params["voice_fx"]][1])
    return f


def eq_bands_problem(value: object) -> str | None:
    """Qué falla en `eq_bands` (lista de {type, freq, gain, q}), o None si es válido."""
    if not isinstance(value, list) or len(value) > EQ_MAX_BANDS:
        return f"«eq_bands» debe ser una lista de hasta {EQ_MAX_BANDS} bandas."
    for band in value:
        if not isinstance(band, dict) or set(band) != {"type", "freq", "gain", "q"} or band["type"] not in EQ_TYPES:
            return "Cada banda del ecualizador es {type: peak, lowshelf o highshelf, freq, gain, q}."
        for key, (lo, hi) in (("freq", EQ_FREQ), ("gain", EQ_GAIN), ("q", EQ_Q)):
            v = band[key]
            if isinstance(v, bool) or not isinstance(v, int | float) or not lo <= v <= hi:
                return f"«{key}» de una banda del ecualizador debe estar entre {lo:g} y {hi:g}."
    return None


def pan_filter(pan: float) -> str | None:
    """Panorámica estéreo con la ley de Web Audio (StereoPannerNode con entrada estéreo, potencia constante): hacia un
    lado, el canal contrario se va mezclando en ese lado; en el extremo todo suena por un altavoz. None si está centrada."""
    if not pan:
        return None
    x = pan + 1 if pan < 0 else pan
    gl, gr = math.cos(x * math.pi / 2), math.sin(x * math.pi / 2)
    if pan < 0:
        return f"pan=stereo|c0=c0+{_g(gl)}*c1|c1={_g(gr)}*c1"
    return f"pan=stereo|c0={_g(gl)}*c0|c1=c1+{_g(gr)}*c0"
