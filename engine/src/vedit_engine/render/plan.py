"""Plan de render (M18): convierte el documento del proyecto en una invocación de FFmpeg.

El plan es puro: no ejecuta nada, así que se puede probar sin codificar. Estrategia:
- Una entrada de FFmpeg por clip, con `-ss`/`-t` (búsqueda precisa del origen sin decodificar desde el inicio).
- Lienzo negro de la duración total; cada clip de vídeo se superpone en su ventana de tiempo,
  de la pista inferior a la superior.
- Los clips de las pistas de gráficos son secuencias de PNG con transparencia que dibuja Electron (`graphics.export`).
- Una transición entre dos clips contiguos se hace con dos tramos extra (el final del primero y el principio del segundo,
  leídos del origen más allá de sus bordes) que `xfade` mezcla durante la ventana de la transición.
- Audio de cada clip retrasado a su posición exacta (en muestras), mezclado y limitado.
- Los instantes se pasan como fracciones de flick: no hay redondeos acumulados.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from fractions import Fraction
from pathlib import Path

import numpy as np

from vedit_core import timebase as tb
from vedit_core.errors import VeditError
from vedit_core.paths import get_paths

from .. import automation
from .. import mosaic as mosaic_mod
from ..audio.filters import clip_chain, pan_filter
from ..cache import ContentCache
from ..effects import apply as effects_apply
from ..effects import mask as mask_mod
from ..graphics import SceneJob, frame_times, resolve_assets
from ..graphics.export import FRAME_PATTERN
from ..graphics.scene import image_sources
from ..media import ffmpeg
from ..media import tools as media_tools
from ..plugins import PluginCatalog
from ..timeline.model import (
    BLEND_MODES,
    BLEND_SWAPPED,
    TRACK_ACCEPTS,
    clip_end,
    media_by_id,
    source_span,
    speed_of,
    timeline_end,
)
from .chapters import chapters_from_markers, ffmetadata
from .nested import MEDIA_PREFIX as NESTED_PREFIX
from .nested import plan_nested
from .profiles import ExportSettings, container_spec, encoder_args

F = tb.FLICKS_PER_SECOND
AUDIO_SAMPLE_RATE_DEFAULT = 48000
VIDEO_TRACKS = ("video", "graphics")
# Etiquetas de color de la salida. El grafo compone siempre en BT.709 (los HDR se convierten antes), pero FFmpeg 8 copia al
# codificador los primarios y la transferencia DEL FOTOGRAMA (fftools/ffmpeg_enc.c) e ignora -color_primaries / -color_trc.
# El lienzo `color=` no los lleva, así que sin esto el archivo saldría con ambos «unknown» (ETAPA4 §25.6 y §26). Solo se
# ponen esos dos: el espacio y el rango SÍ se negocian con el codificador (-colorspace, formato), que convierte los píxeles
# si hace falta; reetiquetarlos aquí falsearía la imagen (un grafo que trabaja en rango completo, como la máscara por
# luminosidad, saldría con los colores estirados).
OUTPUT_COLOR_TAGS = "setparams=color_primaries=bt709:color_trc=bt709"


def _secs(flicks: int, decimals: int = 9, floor: bool = False) -> str:
    """Segundos decimales. `floor` redondea hacia abajo: una duración nunca debe añadir un fotograma extra."""
    scaled = Fraction(flicks * 10**decimals, F)
    value = scaled.__floor__() if floor else round(scaled)
    text = f"{value / 10**decimals:.{decimals}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def filter_path(path: Path) -> str:
    """Ruta lista para un valor de filtro de FFmpeg (barras normales y ':' escapados, p. ej. D\\:/carpeta/x.ass)."""
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def _expr(flicks: int) -> str:
    """Instante exacto como expresión de FFmpeg (flicks / flicks-por-segundo)."""
    return f"({flicks}/{F})"


def _num(x: float) -> str:
    """Número decimal corto para un filtro (sin notación científica)."""
    text = f"{x:.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


@dataclass
class RenderPlan:
    inputs: list[list[str]]
    filter_graph: str
    duration_flicks: int
    width: int
    height: int
    fps: Fraction
    has_audio: bool
    sample_rate: int
    settings: ExportSettings
    summary: dict = field(default_factory=dict)
    # False en el plan de solo audio de la exportación por segmentos (no hay grafo de video ni [vout]).
    has_video: bool = True
    # Subtítulos: texto ASS para grabarlos en la imagen, SRT para la pista seleccionable y archivos independientes.
    ass_text: str | None = None
    srt_text: str | None = None
    subtitle_track: bool = False
    subtitle_language: str = "und"
    sidecars: dict[str, str] = field(default_factory=dict)
    fonts_dir: Path | None = None
    # Parte de audio del grafo hasta la mezcla [amix] (sin el final); sirve para medir la sonoridad.
    audio_graph: str = ""
    # Archivos auxiliares (envolventes de volumen de los keyframes) que el ejecutor escribe antes de lanzar FFmpeg.
    # Las entradas los referencian como {AUX_n}.
    aux_files: list[bytes] = field(default_factory=list)
    # Tablas 3D (.cube) del color de los clips; el ejecutor las escribe y sustituye {LUT_n} en el grafo.
    lut_files: list[str] = field(default_factory=list)
    # Máscaras de forma (imágenes PGM) de los clips: las entradas las referencian como {MASK_n}.
    mask_files: list[bytes] = field(default_factory=list)
    # Gráficos (escenas) que Electron dibuja antes de codificar: las entradas usan {SCENE_n} (carpeta con los PNG).
    scene_jobs: list[SceneJob] = field(default_factory=list)
    # Capítulos desde los marcadores (archivo FFMETADATA que el ejecutor escribe y pasa a `ffmpeg_args`).
    chapters_text: str | None = None
    chapters: list[dict] = field(default_factory=list)

    def with_aux(
        self, paths: list[Path], masks: list[Path] | None = None, scenes: list[Path] | None = None
    ) -> RenderPlan:
        """Copia del plan con las rutas reales de los archivos auxiliares, las máscaras y las carpetas de gráficos."""
        inputs = [[self._sub(a, paths, masks or [], scenes or []) for a in part] for part in self.inputs]
        return replace(self, inputs=inputs)

    @staticmethod
    def _sub(arg: str, aux: list[Path], masks: list[Path], scenes: list[Path]) -> str:
        if arg.startswith("{AUX_") and arg.endswith("}"):
            return str(aux[int(arg[5:-1])])
        if arg.startswith("{MASK_") and arg.endswith("}"):
            return str(masks[int(arg[6:-1])])
        if arg.startswith("{SCENE_"):
            index, _, rest = arg[7:].partition("}")
            return str(scenes[int(index)] / rest.lstrip("/"))
        return arg

    def filter_script(self, ass_path: Path | None, loudnorm: str = "", lut_paths: list[Path] | None = None) -> str:
        """Grafo de filtros con la ruta real del archivo ASS (si se graban subtítulos) y, si se normaliza la
        sonoridad, el filtro `loudnorm` de la segunda pasada (con los valores medidos en la primera)."""
        graph = self.filter_graph.replace("{LOUDNORM}", f"{loudnorm}," if loudnorm else "")
        if self.has_video and self.settings.container == "gif":
            # GIF: paleta de 256 colores calculada para este montaje (mejor que la paleta fija).
            graph += ";[vout]split[gv1][gv2];[gv1]palettegen=stats_mode=diff[gpal];[gv2][gpal]paletteuse=dither=sierra2_4a[gout]"
        for i, path in enumerate(lut_paths or []):
            graph = graph.replace(f"{{LUT_{i}}}", filter_path(path))
        if "{ASS_PATH}" not in graph:
            return graph
        assert ass_path is not None and self.fonts_dir is not None
        return graph.replace("{ASS_PATH}", filter_path(ass_path)).replace("{FONTS_DIR}", filter_path(self.fonts_dir))

    def measure_script(self) -> str:
        """Grafo solo de audio para la primera pasada de la normalización: la misma mezcla, medida con `loudnorm`."""
        s = self.settings
        assert self.audio_graph and s.loudness_lufs is not None
        return (
            f"{self.audio_graph};[amix]loudnorm=I={s.loudness_lufs:g}:TP={s.true_peak_db:g}:LRA={s.loudness_lra:g}"
            ":print_format=json[aout]"
        )

    def measure_args(self, script: Path) -> list[str]:
        args: list[str] = []
        for part in self.inputs:
            args += part
        return [*args, "-vn", "-/filter_complex", str(script), "-map", "[aout]", "-f", "null", "-"]

    def ffmpeg_args(
        self, filter_script: Path, output: Path, srt_path: Path | None = None, chapters_path: Path | None = None
    ) -> list[str]:
        args: list[str] = []
        for part in self.inputs:
            args += part
        if self.subtitle_track:
            assert srt_path is not None
            args += ["-f", "srt", "-i", str(srt_path)]
        sub_index = len(self.inputs)
        if chapters_path is not None:
            chapters_index = len(self.inputs) + (1 if self.subtitle_track else 0)
            args += ["-f", "ffmetadata", "-i", str(chapters_path), "-map_chapters", str(chapters_index)]
        container = container_spec(self.settings.container)
        args += ["-/filter_complex", str(filter_script)]
        if self.has_video:
            args += ["-map", "[gout]" if self.settings.container == "gif" else "[vout]"]
        if self.has_audio:
            args += ["-map", "[aout]"]
        if self.subtitle_track:
            args += [
                "-map",
                f"{sub_index}:0",
                "-c:s",
                container["subs"],
                "-metadata:s:s:0",
                f"language={self.subtitle_language}",
                "-disposition:s:0",
                "default",
            ]
        if self.has_video:
            args += encoder_args(self.settings)
        if self.has_audio:
            args += self._audio_codec_args()
        return args + self._output_args(output)

    def audio_args(self, filter_script: Path, output: Path) -> list[str]:
        """Solo el audio del montaje (mezcla, sonoridad y limitador), codificado en AAC dentro de un MP4 sin video."""
        assert self.has_audio and not self.has_video
        args: list[str] = []
        for part in self.inputs:
            args += part
        args += ["-/filter_complex", str(filter_script), "-map", "[aout]", "-c:a", "aac"]
        args += ["-b:a", f"{self.settings.audio_bitrate_kbps}k", "-ar", str(self.output_sample_rate), "-ac",
                 str(self.settings.audio_channels)]  # fmt: skip
        args += ["-t", _secs(self.duration_flicks, floor=True), "-movflags", "+faststart", "-f", "mp4", str(output)]
        return args

    @property
    def output_sample_rate(self) -> int:
        """La frecuencia pedida o la del proyecto. Opus solo admite 48 kHz (y submúltiplos): un WebM siempre sale a 48 kHz."""
        if self.settings.audio_codec == "libopus":
            return 48000
        return self.settings.audio_rate or self.sample_rate

    def _audio_codec_args(self) -> list[str]:
        codec = self.settings.audio_codec
        args = ["-c:a", codec]
        if codec not in ("pcm_s16le", "flac"):  # sin pérdida: no hay tasa de bits
            args += ["-b:a", f"{self.settings.audio_bitrate_kbps}k"]
        return args + ["-ar", str(self.output_sample_rate), "-ac", str(self.settings.audio_channels)]

    def _output_args(self, output: Path) -> list[str]:
        container = container_spec(self.settings.container)
        args = ["-t", _secs(self.duration_flicks, floor=True)]
        if container["format"] in ("mp4", "mov", "ipod"):
            args += ["-movflags", "+faststart"]
        if self.settings.container == "gif":
            args += ["-loop", "0"]
        return [*args, "-f", container["format"], str(output)]


def _frac(speed: Fraction) -> str:
    return f"{speed.numerator}/{speed.denominator}"


def _source_tags(media: dict) -> str | None:
    """`setparams` que declara el espacio de color REAL del origen (matriz, primarios, transferencia y rango).

    Sin él, FFmpeg supone BT.601 para lo que no está etiquetado y un HD saldría con los colores desplazados. Si el medio
    no declara nada, se supone BT.709 de 720p en adelante y BT.601 por debajo."""
    v = (media.get("probe") or {}).get("video") or {}
    if media["kind"] == "image" or not str(v.get("pix_fmt") or "").startswith(("yuv", "nv", "p0")):
        return None
    ok = lambda value: value if value and value not in ("unknown", "reserved", "unspecified") else None  # noqa: E731
    hd = (v.get("height") or 0) >= 720
    space = ok(v.get("color_space")) or ("bt709" if hd else "smpte170m")
    prim = ok(v.get("color_primaries")) or ("bt709" if hd else "smpte170m")
    trc = ok(v.get("color_transfer")) or ("bt709" if hd else "smpte170m")
    rng = "pc" if v.get("color_range") == "pc" else "tv"
    return f"setparams=colorspace={space}:color_primaries={prim}:color_trc={trc}:range={rng}"


HDR_TRANSFERS = ("arib-std-b67", "smpte2084")


def is_hdr(media: dict) -> bool:
    v = (media.get("probe") or {}).get("video") or {}
    return (v.get("color_transfer") or "").lower() in HDR_TRANSFERS


def _hdr_filters(media: dict) -> list[str]:
    """Tone mapping de un origen HDR (HLG o PQ) a SDR BT.709. Sin él, un video HDR se vería lavado y apagado, porque la
    transferencia y los primarios BT.2020 se tratarían como si fueran BT.709."""
    if not is_hdr(media):
        return []
    return [
        "zscale=t=linear:npl=100",
        "format=gbrpf32le",
        "zscale=p=bt709",
        "tonemap=tonemap=hable:desat=0",
        "zscale=t=bt709:m=bt709:r=tv",
        "format=yuv420p",
    ]


def _color_filters(color: dict, luts: list[str]) -> list[str]:
    """Aplica el color del clip con una LUT 3D horneada (la misma que usa la vista previa)."""
    from ..color import bake, is_identity, load_cube, to_cube

    if is_identity(color):
        return []
    user = load_cube(color["lut"]) if color.get("lut") else None
    luts.append(to_cube(bake(color, user_lut=user), "vedit-clip"))
    return [
        "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv",
        "format=gbrp",
        f"lut3d=file='{{LUT_{len(luts) - 1}}}':interp=trilinear",
        "scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int",
        "format=yuv420p",
    ]


@dataclass
class _Ctx:
    """Utilidades del plan que dependen del estado de la construcción (entradas, tablas, máscaras, plugins)."""

    W: int
    H: int
    fit: str
    fps: Fraction
    luts: list[str]
    catalog_loader: Callable[[], PluginCatalog]
    _catalog: PluginCatalog | None = None

    @property
    def fps_text(self) -> str:
        return f"{self.fps.numerator}/{self.fps.denominator}"

    @property
    def catalog(self) -> PluginCatalog:
        if self._catalog is None:
            self._catalog = self.catalog_loader()
        return self._catalog


@dataclass
class _Chain:
    """Filtros de un clip de vídeo. Con máscara (opacidad con keyframes o de forma), `pre` llega hasta la imagen, la
    máscara se fusiona como canal alfa y `post` sigue después."""

    pre: list[str]
    post: list[str] = field(default_factory=list)
    pos: str = "x=0:y=0"
    opacity_expr: str | None = None
    shape: dict | None = None
    alpha_effect: bool = False
    # Mosaico de caras: `head` son los filtros hasta la imagen original (antes del encuadre); el mosaico se pone ahí.
    head: list[str] = field(default_factory=list)
    mosaic: dict | None = None

    @property
    def masked(self) -> bool:
        return self.opacity_expr is not None or self.shape is not None

    def joined(self) -> str:
        return ",".join(self.pre + self.post)


def _geometry(clip: dict, media: dict, ctx: _Ctx, dur: int) -> list[str]:
    """Del origen al cuadro del proyecto: etiquetas de color, velocidad, HDR, ajuste y escala fija. `dur` es lo que
    debe durar la imagen resultante (el clip entero o el tramo de una transición)."""
    return _source_filters(clip, media, ctx, dur) + _fit_filters(clip, ctx)


def _source_filters(clip: dict, media: dict, ctx: _Ctx, dur: int) -> list[str]:
    """La imagen original del clip a su tiempo: estabilización, etiquetas de color, velocidad y HDR (sin escalar)."""
    params = clip.get("params") or {}
    speed = speed_of(clip)
    f: list[str] = []
    stab = params.get("stabilize")
    if stab and media["kind"] == "video" and speed != 0:
        # La entrada empieza donde empezó el análisis (los movimientos del .trf van por número de fotograma): se
        # estabiliza y después se descarta lo que hay antes del clip.
        f += [
            media_tools.stabilize_transform(Path(stab["file"]), stab["smoothing"]),
            f"trim=start={_secs(clip['source_in'] - stab['from'])}",
            "setpts=PTS-STARTPTS",
        ]
    tags = _source_tags(media)
    if tags:
        f.append(tags)
    if media["kind"] != "image":
        if speed == 0:
            # Fotograma congelado: se toma un fotograma del origen y se repite durante toda la duración del clip.
            f += [
                "trim=end_frame=1",
                "setpts=PTS-STARTPTS",
                "loop=loop=-1:size=1:start=0",
                f"fps={ctx.fps_text}",
                f"trim=duration={_secs(dur)}",
                "setpts=PTS-STARTPTS",
            ]
        elif speed != 1:
            # Velocidad constante: se cambia la escala de tiempo y se regulariza la cadencia de fotogramas.
            f += [
                f"setpts=(PTS-STARTPTS)*{speed.denominator}/{speed.numerator}",
                f"fps={ctx.fps_text}",
                f"trim=duration={_secs(dur)}",
                "setpts=PTS-STARTPTS",
            ]
    return f + _hdr_filters(media)


def _fit_filters(clip: dict, ctx: _Ctx) -> list[str]:
    """Del tamaño original al cuadro del proyecto: ajuste (barras o llenar) y escala del clip."""
    params = clip.get("params") or {}
    f: list[str] = []
    if ctx.fit == "cover":
        f += [
            f"scale={ctx.W}:{ctx.H}:force_original_aspect_ratio=increase:force_divisible_by=2:out_color_matrix=bt709",
            f"crop={ctx.W}:{ctx.H}",
        ]
    else:
        f += [f"scale={ctx.W}:{ctx.H}:force_original_aspect_ratio=decrease:force_divisible_by=2:out_color_matrix=bt709"]
    scale = params.get("scale", 1)
    if scale != 1:
        f.append(f"scale=trunc(iw*{scale}/2)*2:trunc(ih*{scale}/2)*2")
    f.append("setsar=1")
    return f


def _look_filters(params: dict, ctx: _Ctx) -> tuple[list[str], bool]:
    """Color y efectos del clip (en ese orden). Devuelve los filtros y si algún efecto deja transparencia."""
    f: list[str] = []
    alpha = False
    if params.get("color"):
        f += _color_filters(params["color"], ctx.luts)
    if params.get("effects"):
        chains, alpha = effects_apply.filters(params["effects"], ctx.catalog)
        f += chains
    return f, alpha


def _zoom_filters(clip: dict, ctx: _Ctx, animated: bool = True) -> list[str]:
    """Zoom (estático o animado, estilo Ken Burns): el cuadro entero se amplía y se recorta una ventana del tamaño
    original centrada en el punto de foco (ajustada a los bordes). El cuadro se rellena antes de forma transparente
    hasta el lienzo, así el zoom también agranda las franjas de un video con otra proporción."""
    params = clip.get("params") or {}
    auto = clip.get("automation") or {}
    z_auto = auto.get("zoom") if animated else None
    z = params.get("zoom", 1)
    if not z_auto and z == 1:
        return []
    W, H = ctx.W, ctx.H
    zoom = automation.ffmpeg_expr(z_auto, "t") if z_auto else f"{z:g}"
    fx = (
        automation.ffmpeg_expr(auto["focus_x"], "t")
        if animated and auto.get("focus_x")
        else f"{params.get('focus_x', 0.5):g}"
    )
    fy = (
        automation.ffmpeg_expr(auto["focus_y"], "t")
        if animated and auto.get("focus_y")
        else f"{params.get('focus_y', 0.5):g}"
    )
    zw, zh = f"trunc({W}*({zoom})/2)*2", f"trunc({H}*({zoom})/2)*2"  # tamaño ampliado (par), como lo calcula `scale`
    f = ["format=yuva420p", f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black@0"]
    if z_auto:
        f.append(f"scale=w='{zw}':h='{zh}':eval=frame:flags=bicubic")
    else:
        f.append(f"scale={zw}:{zh}:flags=bicubic")
    # `crop` conoce el ancho de entrada de la configuración, no el de cada fotograma: el tamaño ampliado se recalcula aquí.
    f.append(f"crop={W}:{H}:x='min(max({zw}*({fx})-{W}/2,0),{zw}-{W})':y='min(max({zh}*({fy})-{H}/2,0),{zh}-{H})'")
    return f


def _fitted_size(media: dict, ctx: _Ctx) -> tuple[float, float]:
    """Tamaño (px) de la imagen de un medio ajustada al lienzo, antes de la escala del clip (como `scale ... decrease`)."""
    video = (media.get("probe") or {}).get("video") or {}
    sw, sh = video.get("width"), video.get("height")
    if ctx.fit == "cover" or not sw or not sh:
        return float(ctx.W), float(ctx.H)
    if video.get("rotation") in (90, 270, -90):
        sw, sh = sh, sw
    ratio = min(ctx.W / sw, ctx.H / sh)
    return sw * ratio, sh * ratio


def _zoomed(clip: dict) -> bool:
    return (clip.get("params") or {}).get("zoom", 1) != 1 or bool((clip.get("automation") or {}).get("zoom"))


def _transform(clip: dict, frame: tuple[float, float], scale: float) -> tuple[list[str], tuple[str, str] | None]:
    """Recorte, volteo y rotación (tras la máscara, los fundidos y la opacidad) y el desplazamiento que coloca el resultado.

    Con la imagen del clip de tamaño `frame` (px, antes de `scale`), un punto p relativo a su centro termina en
    P + A + R·scale·F·(p − A) (A = anclaje, F = volteo, R = rotación), como la vista previa con CSS. La imagen recortada,
    volteada y girada sobre su propio centro se superpone con su centro en P + A + R·scale·F·(C − A), con C = centro de lo
    que queda tras el recorte. Devuelve los filtros y la parte de esa posición que no es P (o None si es cero)."""
    params = clip.get("params") or {}
    auto = clip.get("automation") or {}
    w0, h0 = frame
    left, right = params.get("crop_left", 0), params.get("crop_right", 0)
    top, bottom = params.get("crop_top", 0), params.get("crop_bottom", 0)
    fx = -1 if params.get("flip_h") else 1
    fy = -1 if params.get("flip_v") else 1
    rot_auto = auto.get("rotation")
    rot = params.get("rotation", 0)
    f: list[str] = []
    if left or right or top or bottom or fx < 0 or fy < 0 or rot or rot_auto:
        f.append("format=rgba")  # la rotación deja esquinas transparentes; el recorte no exige dimensiones pares
    if left or right or top or bottom:
        f.append(
            f"crop=w=iw*{_num(1 - left - right)}:h=ih*{_num(1 - top - bottom)}:x=iw*{_num(left)}:y=ih*{_num(top)}:exact=1"
        )
    if fx < 0:
        f.append("hflip")
    if fy < 0:
        f.append("vflip")
    if rot_auto:
        angle = f"({automation.ffmpeg_expr(rot_auto, 't')})*PI/180"
        f.append(f"rotate=a='{angle}':ow='hypot(iw,ih)':oh='hypot(iw,ih)':c=black@0")
    elif rot % 360:
        quarter = {90: "transpose=clock", 270: "transpose=cclock", 180: "hflip,vflip"}.get(round(rot % 360, 9))
        if quarter:  # giros exactos sin interpolar
            f.append(quarter)
        else:
            a = f"{_num(rot)}*PI/180"
            f.append(f"rotate=a='{a}':ow='rotw({a})':oh='roth({a})':c=black@0")
    ax = (params.get("anchor_x", 0.5) - 0.5) * w0
    ay = (params.get("anchor_y", 0.5) - 0.5) * h0
    cx = (left - right) / 2 * w0
    cy = (top - bottom) / 2 * h0
    vx, vy = scale * fx * (cx - ax), scale * fy * (cy - ay)
    if rot_auto:
        theta = f"(({automation.ffmpeg_expr(rot_auto, 't', clip['timeline_start'])})*PI/180)"
        cos, sin = f"cos{theta}", f"sin{theta}"
        dx = f"{_num(ax)}+({_num(vx)})*{cos}-({_num(vy)})*{sin}"
        dy = f"{_num(ay)}+({_num(vx)})*{sin}+({_num(vy)})*{cos}"
        return f, (dx, dy)
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    dx_n, dy_n = ax + vx * c - vy * s, ay + vx * s + vy * c
    if abs(dx_n) < 1e-6 and abs(dy_n) < 1e-6:
        return f, None
    return f, (_num(dx_n), _num(dy_n))


def _tail(clip: dict, f: list[str], ctx: _Ctx, frame: tuple[float, float] | None = None, scale: float = 1.0) -> _Chain:
    """Opacidad, máscara, fundidos, transformaciones y posición en el tiempo: lo que se aplica tras los efectos.
    `frame` es el tamaño (px) de la imagen del clip antes de su escala `scale` (el lienzo si no se indica)."""
    params = clip.get("params") or {}
    auto = clip.get("automation") or {}
    dur = clip["duration"]
    shape = params.get("mask")
    opacity_expr: str | None = None
    opacity = params.get("opacity", 1)
    fade_in, fade_out = params.get("fade_in", 0), params.get("fade_out", 0)
    pre = list(f)
    post: list[str] = []
    if auto.get("opacity"):
        # Opacidad con keyframes: la curva se evalúa (T = segundos desde el inicio del clip) sobre una máscara minúscula
        # que se escala al tamaño de la imagen y se fusiona como canal alfa. Evaluar la expresión en cada píxel con
        # `geq` era ~12 veces más lento a 1080p.
        opacity_expr = automation.ffmpeg_expr(auto["opacity"], "T")
        pre.append("format=yuva420p")
    elif shape:
        pre.append("format=yuva420p")
    target = post if (opacity_expr is not None or shape) else pre
    if opacity_expr is None and opacity < 1:
        target += [
            "format=rgba",
            f"colorchannelmixer=aa={opacity}",
            "format=yuva420p" if (fade_in or fade_out) else "format=rgba",
        ]
    elif opacity_expr is None and (fade_in or fade_out) and not shape:
        target.append("format=yuva420p")
    if fade_in:
        target.append(f"fade=t=in:st=0:d={_secs(min(fade_in, dur))}:alpha=1")
    if fade_out:
        target.append(f"fade=t=out:st={_secs(max(0, dur - min(fade_out, dur)))}:d={_secs(min(fade_out, dur))}:alpha=1")
    moves, extra = _transform(clip, frame or (float(ctx.W), float(ctx.H)), scale)
    target += moves
    start = clip["timeline_start"]
    target.append(f"setpts=PTS+{_expr(start)}/TB")
    x = automation.ffmpeg_expr(auto["x"], "t", start) if auto.get("x") else params.get("x", 0)
    y = automation.ffmpeg_expr(auto["y"], "t", start) if auto.get("y") else params.get("y", 0)
    ex, ey = (f"+({extra[0]})", f"+({extra[1]})") if extra else ("", "")
    pos = f"x='(main_w-overlay_w)/2+({x})*main_w{ex}':y='(main_h-overlay_h)/2+({y})*main_h{ey}'"
    return _Chain(pre, post, pos, opacity_expr, shape)


def _video_chain(clip: dict, media: dict, ctx: _Ctx) -> _Chain:
    """Filtros de un clip de vídeo o imagen."""
    mosaic = (clip.get("params") or {}).get("face_mosaic")
    head = _source_filters(clip, media, ctx, clip["duration"])
    f = _fit_filters(clip, ctx) if mosaic else head + _fit_filters(clip, ctx)
    look, alpha = _look_filters(clip.get("params") or {}, ctx)
    f += look + _zoom_filters(clip, ctx)
    if _zoomed(clip):  # el zoom deja una imagen del tamaño del lienzo que ya incluye la escala
        chain = _tail(clip, f, ctx)
    else:
        chain = _tail(clip, f, ctx, _fitted_size(media, ctx), (clip.get("params") or {}).get("scale", 1))
    chain.alpha_effect = alpha
    if mosaic:
        chain.head, chain.mosaic = head, mosaic
    return chain


def _scene_chain(clip: dict, ctx: _Ctx) -> _Chain:
    """Un clip de gráficos: los PNG con transparencia de la escena, convertidos a YUV con alfa (BT.709)."""
    f = [
        "format=rgba",
        "setsar=1",
        f"scale={ctx.W}:{ctx.H}:out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int",
        "format=yuva420p",
    ]
    return _tail(clip, f, ctx)


def _window_chain(clip: dict, media: dict, ctx: _Ctx, dur: int) -> list[str]:
    """Imagen de un clip para el tramo de una transición: sobre el lienzo completo y opaca (negro de fondo)."""
    f = _geometry(clip, media, ctx, dur)
    look, _ = _look_filters(clip.get("params") or {}, ctx)
    f += look + _zoom_filters(clip, ctx, animated=False)
    f += ["format=yuv420p", f"pad={ctx.W}:{ctx.H}:(ow-iw)/2:(oh-ih)/2:color=black", "setsar=1"]
    return f


def _time_stretch(speed: Fraction) -> list[str]:
    """Cambio de velocidad del audio conservando el tono. `rubberband` conserva mucho mejor los ataques (el desfase del
    inicio de un sonido queda en ±16 ms a 0,5× frente a −40 ms con `atempo`); si el FFmpeg no lo trae se usa `atempo`."""
    if "rubberband" in ffmpeg.filters():
        return [f"rubberband=tempo={float(speed):.9g}:transients=crisp:window=short:pitchq=quality"]
    return _atempo(speed)


def _atempo(speed: Fraction) -> list[str]:
    """Cadena de `atempo` (cada etapa admite 0,5–2) para un cambio de velocidad constante conservando el tono."""
    s = float(speed)
    stages: list[str] = []
    while s > 2.0 + 1e-9:
        stages.append("atempo=2.0")
        s /= 2.0
    while s < 0.5 - 1e-9:
        stages.append("atempo=0.5")
        s /= 0.5
    if abs(s - 1.0) > 1e-9:
        stages.append(f"atempo={s:.9g}")
    return stages


ENVELOPE_RATE = 4000  # Hz de la curva de volumen de los keyframes (se remuestrea a la frecuencia del proyecto)
ENVELOPE_TAIL_S = 1.0


def _audio_statements(
    clip: dict,
    track_db: float,
    sr: int,
    k: int,
    label: str,
    add_aux: Callable[[bytes], int],
    lead: int = 0,
    tail: int = 0,
    track_pan: float = 0,
) -> list[str]:
    """Sentencias del grafo de audio de un clip: de `[k:a:0]` a `[label]`. `lead` y `tail` son los flicks de entrada y
    salida que cubren una transición (el audio sube o baja a través del corte)."""
    params = clip.get("params") or {}
    auto = (clip.get("automation") or {}).get("volume_db")
    dur = clip["duration"]
    speed = speed_of(clip)
    head = [f"aformat=sample_fmts=fltp:sample_rates={sr}:channel_layouts=stereo", *clip_chain(params)]
    if speed != 1:
        head += _time_stretch(speed)
    if speed != 1 or params.get("voice_fx"):  # el eco alarga el audio: no debe invadir el clip siguiente
        head.append(f"atrim=duration={_secs(dur)}")
        head.append("asetpts=PTS-STARTPTS")
    fade_in, fade_out = max(params.get("fade_in", 0), lead), max(params.get("fade_out", 0), tail)
    if fade_in:
        head.append(f"afade=t=in:st=0:d={_secs(min(fade_in, dur))}")
    if fade_out:
        head.append(f"afade=t=out:st={_secs(max(0, dur - min(fade_out, dur)))}:d={_secs(min(fade_out, dur))}")
    db = params.get("volume_db", 0) + track_db
    if db:
        head.append(f"volume={db}dB")
    # Panorámica del clip y después la de su pista (en el editor, dos StereoPannerNode seguidos: mismo resultado).
    for pan in (pan_filter(params.get("pan", 0)), pan_filter(track_pan)):
        if pan:
            head.append(pan)
    tail_f: list[str] = []
    samples = round(Fraction(clip["timeline_start"] * sr, F))
    if samples:
        tail_f.append(f"adelay=delays={samples}S:all=1")
    if not auto:
        return [f"[{k}:a:0]{','.join([*head, *tail_f])}[{label}]"]
    # Volumen con keyframes: una envolvente de ganancia (dB sumados al volumen fijo) multiplica el audio del clip.
    gain_db = automation.sample(auto, dur + int(ENVELOPE_TAIL_S * F), ENVELOPE_RATE)
    env = np.power(10.0, gain_db / 20.0).astype("<f4")
    env_input = add_aux(env.tobytes())
    return [
        f"[{k}:a:0]{','.join(head)}[{label}p]",
        f"[{env_input}:a]aresample={sr},aformat=sample_fmts=fltp:channel_layouts=stereo[{label}e]",
        f"[{label}p][{label}e]amultiply[{label}m]",
        f"[{label}m]{','.join(tail_f) if tail_f else 'anull'}[{label}]",
    ]


@dataclass
class _Transition:
    """Transición entre dos clips contiguos de una pista: `before`/`after` son los flicks que ocupa a cada lado del corte."""

    prev: dict
    clip: dict
    plugin: str
    params: dict
    duration: int
    before: int
    after: int

    @property
    def cut(self) -> int:
        return self.clip["timeline_start"]


def _find_transitions(clips: list[dict], fps: Fraction, warnings: list[str]) -> dict[str, _Transition]:
    """Transiciones válidas de una pista (clave: id del clip que entra)."""
    frame = Fraction(F) / fps
    found: dict[str, _Transition] = {}
    for prev, clip in zip(clips, clips[1:], strict=False):
        spec = clip.get("transition")
        if not spec:
            continue
        if clip_end(prev) != clip["timeline_start"]:
            warnings.append("Una transición se ignoró: los clips ya no están contiguos.")
            continue
        frames = max(2, round(Fraction(spec["duration"]) / frame))
        half = frames // 2
        found[clip["id"]] = _Transition(
            prev, clip, spec["plugin"], spec.get("params") or {}, round(frames * frame),
            round(half * frame), round((frames - half) * frame),
        )  # fmt: skip
    return found


def build_plan(
    doc: dict,
    settings: ExportSettings,
    media_paths: dict[str, Path] | None = None,
    fonts_dir: Path | None = None,
    catalog: PluginCatalog | None = None,
    *,
    video: bool = True,
    audio: bool = True,
    duration_flicks: int | None = None,
    cues: list[dict] | None = None,
    lead_flicks: int = 0,
    markers: list[dict] | None = None,
) -> RenderPlan:
    """Construye el plan. `media_paths` permite sustituir la ruta de un medio (p. ej. para pruebas).

    `video=False` / `audio=False` omiten esa parte (la exportación por segmentos renderiza el video por trozos y el audio
    de una vez); `duration_flicks` fija la duración cuando el tramo termina en un hueco (un segmento no acaba en su
    último clip); `cues` sustituye a los subtítulos proyectados del documento (los de un segmento, ya desplazados).
    `lead_flicks` es el margen del principio que se compone pero no sale en el archivo (exportar un tramo: ver
    `excerpt`); `cues` y `markers` cuentan entonces desde el final de ese margen."""
    if doc.get("sequences"):
        # Clips compuestos sin aplanar (comprobaciones antes de encolar): cada uno apunta a la ruta que tendrá su
        # intermedio. La exportación de verdad los renderiza antes con `nested.render_nested`.
        doc, _ = plan_nested(doc, settings, ContentCache(Path("intermedios-sin-renderizar")))
    tracks = doc["timeline"]["tracks"]
    # El formato manda: solo audio no lleva imagen y un GIF no lleva sonido.
    video = video and settings.container_kind != "audio"
    audio = audio and settings.container_kind != "gif"
    total = duration_flicks if duration_flicks is not None else timeline_end(doc)
    if total - lead_flicks <= 0:
        raise VeditError("render.empty", "No hay nada que exportar: la línea de tiempo está vacía.")
    media = media_by_id(doc)
    W, H = settings.width, settings.height
    fps = settings.fps or Fraction(doc["settings"]["fps"]["num"], doc["settings"]["fps"]["den"])
    sr = doc["settings"].get("sample_rate") or AUDIO_SAMPLE_RATE_DEFAULT
    fps_text = f"{fps.numerator}/{fps.denominator}"
    any_solo = any(t.get("solo") for t in tracks)

    inputs: list[list[str]] = []
    clip_input: dict[str, int] = {}  # clip -> entrada de FFmpeg (un clip de vídeo aporta imagen y audio)
    video_parts: list[str] = []
    audio_labels: list[str] = []
    audio_parts: list[str] = []
    overlay_parts: list[str] = []
    last = "base"

    aux_files: list[bytes] = []
    lut_files: list[str] = []
    mask_files: list[bytes] = []
    scene_jobs: list[SceneJob] = []
    warnings: list[str] = []
    ctx = _Ctx(W, H, settings.fit, fps, lut_files, lambda: catalog or PluginCatalog.load(), catalog)

    def add_aux(data: bytes) -> int:
        """Entrada de FFmpeg para un archivo auxiliar (curva de volumen en f32 mono); devuelve su índice."""
        aux_files.append(data)
        inputs.append(["-f", "f32le", "-ar", str(ENVELOPE_RATE), "-ac", "1", "-i", f"{{AUX_{len(aux_files) - 1}}}"])
        return len(inputs) - 1

    def media_file(m: dict) -> Path:
        path = (media_paths or {}).get(m["id"]) or Path(m["path"])
        if m["id"].startswith(NESTED_PREFIX):
            return Path(path)  # intermedio de un clip compuesto: existe al ejecutar (ver nested.render_nested)
        if not Path(path).is_file():
            raise VeditError(
                "render.media_missing", f"No se encuentra el archivo original: {Path(path).name}", str(path)
            )
        return Path(path)

    def add_input(clip: dict, m: dict, for_audio: bool = False) -> int:
        path = media_file(m)
        dur = _secs(clip["duration"])
        stab = (clip.get("params") or {}).get("stabilize")
        if stab and not for_audio and m["kind"] == "video" and speed_of(clip) != 0:
            # Estabilizado: la imagen se lee desde el principio del tramo analizado (ver _geometry); el sonido del clip
            # usa su propia entrada normal.
            if not Path(stab["file"]).is_file():
                raise VeditError(
                    "render.stabilize_missing",
                    "Falta el análisis de la estabilización de un clip: vuelve a estabilizarlo.",
                    clip["id"],
                )
            end = clip["source_in"] + source_span(clip)
            inputs.append(["-ss", _secs(stab["from"]), "-t", _secs(end - stab["from"]), "-i", str(path)])
            return len(inputs) - 1
        if m["kind"] == "image":
            inputs.append(["-loop", "1", "-framerate", fps_text, "-t", dur, "-i", str(path)])
        elif speed_of(clip) == 0:  # fotograma congelado: basta un instante del origen
            inputs.append(["-ss", _secs(clip["source_in"]), "-t", "1", "-i", str(path)])
        else:
            inputs.append(["-ss", _secs(clip["source_in"]), "-t", _secs(source_span(clip)), "-i", str(path)])
        clip_input[clip["id"]] = len(inputs) - 1
        return len(inputs) - 1

    def add_scene_input(clip: dict) -> int:
        scene = clip["scene"]
        needed = {s.partition(":")[2] for s in image_sources(scene) if s.startswith("media:")}
        paths = {mid: str(media_file(media[mid])) for mid in needed if mid in media}
        job = SceneJob(
            scene,
            W,
            H,
            frame_times(scene, clip.get("source_in", 0), clip["duration"], fps),
            resolve_assets(scene, paths),
        )
        scene_jobs.append(job)
        n = len(scene_jobs) - 1
        if job.static:
            inputs.append(
                [
                    "-loop",
                    "1",
                    "-framerate",
                    fps_text,
                    "-t",
                    _secs(clip["duration"]),
                    "-i",
                    f"{{SCENE_{n}}}/frame_000000.png",
                ]
            )
        else:
            inputs.append(["-framerate", fps_text, "-start_number", "0", "-i", f"{{SCENE_{n}}}/{FRAME_PATTERN}"])
        return len(inputs) - 1

    def add_mask_input(shape: dict, length: int) -> int:
        mask_files.append(mask_mod.pgm(shape, W, H))
        inputs.append(
            ["-loop", "1", "-framerate", fps_text, "-t", _secs(length), "-i", f"{{MASK_{len(mask_files) - 1}}}"]
        )
        return len(inputs) - 1

    def add_segment_input(clip: dict, m: dict, src_start: int, span: int) -> int:
        """Entrada para el tramo de una transición: [src_start, src_start + span) del origen (se recorta a lo disponible)."""
        path = media_file(m)
        if m["kind"] == "image":
            inputs.append(["-loop", "1", "-framerate", fps_text, "-t", _secs(span), "-i", str(path)])
        else:
            inputs.append(["-ss", _secs(max(0, src_start)), "-t", _secs(max(span, F // 10)), "-i", str(path)])
        return len(inputs) - 1

    def layer(chain: _Chain, k: int, n: int, clip_dur: int, clip: dict | None = None, media_: dict | None = None) -> list[str]:
        """Sentencias del grafo que producen `[cv{n}]` a partir de la entrada `k`."""
        source, stmts = f"{k}:v", []
        if chain.mosaic and clip is not None and media_ is not None:  # caras pixeladas sobre la imagen original
            stmts.append(f"[{k}:v]{','.join(chain.head) or 'null'}[fs{n}]")
            height = ((media_.get("probe") or {}).get("video") or {}).get("height") or H
            more, source = mosaic_mod.statements(chain.mosaic, clip, f"fs{n}", n, height)
            stmts += more
        if not chain.masked:
            return [*stmts, f"[{source}]{chain.joined() or 'null'}[cv{n}]"]
        length = clip_dur + F
        stmts.append(f"[{source}]{','.join(chain.pre) or 'null'}[pv{n}]")
        masks: list[str] = []
        if chain.opacity_expr is not None:
            stmts.append(
                f"color=c=white:s=16x16:r={fps_text}:d={_secs(length)},format=gray,"
                f"geq=lum='255*clip({chain.opacity_expr},0,1)'[om{n}]"
            )
            masks.append(f"om{n}")
        if chain.shape is not None:
            stmts.append(f"[{add_mask_input(chain.shape, length)}:v]format=gray[sm{n}]")
            masks.append(f"sm{n}")
        cur = f"pv{n}"
        scaled: list[str] = []
        for j, label in enumerate(masks):
            stmts.append(f"[{label}][{cur}]scale2ref[mr{n}_{j}][pr{n}_{j}]")
            scaled.append(f"mr{n}_{j}")
            cur = f"pr{n}_{j}"
        mask_label = scaled[0]
        for j, extra in enumerate(scaled[1:]):
            stmts.append(f"[{mask_label}][{extra}]blend=all_mode=multiply[mm{n}_{j}]")
            mask_label = f"mm{n}_{j}"
        post = ("," + ",".join(chain.post)) if chain.post else ""
        stmts.append(f"[{cur}][{mask_label}]alphamerge{post}[cv{n}]")
        return stmts

    # Vídeo y gráficos: de la pista inferior a la superior (tracks[0] es la fila de arriba).
    layers = 0
    overlays = 0
    hdr_clips = 0
    transitions_used = 0
    effects_used = 0
    transitions_by_clip: dict[str, _Transition] = {}
    outgoing: dict[str, _Transition] = {}
    for track in tracks:
        if track["kind"] == "video":
            found = _find_transitions(sorted(track["clips"], key=lambda c: c["timeline_start"]), fps, warnings)
            transitions_by_clip.update(found)
            outgoing.update({t.prev["id"]: t for t in found.values()})

    def overlay(label: str, pos: str, enable: str, blend: str | None = None) -> None:
        nonlocal last, overlays
        overlays += 1
        n = overlays
        if not blend:
            overlay_parts.append(f"[{last}][{label}]overlay={pos}:enable='{enable}':eof_action=pass:format=auto[ov{n}]")
            last = f"ov{n}"
            return
        # Modo de fusión: la capa sobre un lienzo transparente del tamaño del cuadro, mezclada en RGB (BT.709, como el
        # navegador) con lo de abajo, y aplicada solo donde la capa se ve (su alfa como máscara de `maskedmerge`).
        to_rgb = "scale=in_color_matrix=bt709:in_range=tv,format=gbrp"
        overlay_parts.extend([
            f"color=c=black@0:s={W}x{H}:r={fps_text}:d={_secs(total, floor=True)},format=yuva444p[bc{n}]",
            f"[bc{n}][{label}]overlay={pos}:enable='{enable}':eof_action=pass:format=yuv444[bt{n}]",
            f"[bt{n}]split[btc{n}][bta{n}]",
            f"[btc{n}]{to_rgb}[btr{n}]",
            f"[bta{n}]alphaextract,format=gbrp[btm{n}]",
            f"[{last}]{to_rgb},split[bb{n}][bbm{n}]",
            (f"[btr{n}][bb{n}]" if blend in BLEND_SWAPPED else f"[bb{n}][btr{n}]") + f"blend=all_mode={BLEND_MODES[blend][0]}[bl{n}]",
            f"[bbm{n}][bl{n}][btm{n}]maskedmerge,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[ov{n}]",
        ])
        last = f"ov{n}"

    def build_layer(track: dict, clip: dict) -> tuple[str, _Chain] | None:
        """Entrada y cadena de un clip de imagen: produce `[cv{n}]` (None si es un gráfico sin escena)."""
        nonlocal layers, hdr_clips, effects_used
        layer_media = None
        if track["kind"] == "graphics":
            if not clip.get("scene"):
                return None
            k = add_scene_input(clip)
            chain = _scene_chain(clip, ctx)
        else:
            m = media[clip["media_id"]]
            k = add_input(clip, m)
            chain = _video_chain(clip, m, ctx)
            layer_media = m
            hdr_clips += is_hdr(m)
            effects_used += sum(1 for e in (clip.get("params") or {}).get("effects") or [] if e.get("enabled", True))
        layers += 1
        video_parts.extend(layer(chain, k, layers, clip["duration"], clip, layer_media))
        return f"cv{layers}", chain

    # Máscaras de pista: un clip con `track_matte` solo se ve donde lo dejan los clips de la pista de ENCIMA que coinciden
    # con él en el tiempo (por su alfa o por su luminosidad). Esos clips hacen de máscara y no se dibujan (aunque la pista
    # esté oculta, que es lo habitual).
    canvas = f"color=c=black@0:s={W}x{H}:r={fps_text}:d={_secs(total, floor=True)},format=yuva444p"
    matte_of: dict[str, list[tuple[dict, dict]]] = {}
    for i, track in enumerate(tracks):
        if not video or track["kind"] not in VIDEO_TRACKS or track.get("hidden"):
            continue
        for clip in track["clips"]:
            if not (clip.get("params") or {}).get("track_matte"):
                continue
            above = tracks[i - 1] if i > 0 and tracks[i - 1]["kind"] in VIDEO_TRACKS else None
            found = [(above, m) for m in (above["clips"] if above else [])
                     if m["timeline_start"] < clip_end(clip) and clip["timeline_start"] < clip_end(m)]  # fmt: skip
            if not found:
                warnings.append("Un clip usa la pista de encima como máscara, pero no hay nada encima: no se verá.")
            matte_of[clip["id"]] = found
    consumed = {m["id"] for found in matte_of.values() for _, m in found}
    mattes = 0

    def matted(content: str, pos: str, enable: str, clip: dict) -> str:
        """La capa del clip sobre un lienzo transparente con su alfa multiplicado por la máscara: `[mt{n}]`."""
        nonlocal mattes
        mattes += 1
        n = mattes
        spec = clip["params"]["track_matte"]
        parts, cur = [f"{canvas}[mc{n}_0]"], f"mc{n}_0"
        for j, (mtrack, mclip) in enumerate(matte_of[clip["id"]], start=1):
            built = build_layer(mtrack, mclip)
            if built is None:
                continue
            label, mchain = built
            on = f"between(t,{_expr(mclip['timeline_start'])},{_expr(clip_end(mclip))})"
            parts.append(f"[{cur}][{label}]overlay={mchain.pos}:enable='{on}':eof_action=pass:format=yuv444[mc{n}_{j}]")
            cur = f"mc{n}_{j}"
        if spec["mode"] == "alpha":
            parts.append(f"[{cur}]alphaextract[mm{n}]")
        else:  # luminosidad de la máscara sobre negro (lo transparente cuenta como negro), en rango completo 0–255
            parts.append(f"color=c=black:s={W}x{H}:r={fps_text}:d={_secs(total, floor=True)},format=yuv444p[mk{n}]")
            parts.append(f"[mk{n}][{cur}]overlay=format=yuv444,scale=in_range=tv:out_range=pc,format=gray[mm{n}]")
        mask = f"mm{n}"
        if spec.get("invert"):
            parts.append(f"[{mask}]negate[mi{n}]")
            mask = f"mi{n}"
        parts += [
            f"{canvas}[cc{n}]",
            f"[cc{n}][{content}]overlay={pos}:enable='{enable}':eof_action=pass:format=yuv444[ct{n}]",
            f"[ct{n}]split[ctc{n}][cta{n}]",
            f"[cta{n}]alphaextract[ca{n}]",
            f"[ca{n}][{mask}]blend=all_mode=multiply[na{n}]",  # se conserva el alfa propio del clip (opacidad, bordes)
            f"[ctc{n}][na{n}]alphamerge[mt{n}]",
        ]
        video_parts.extend(parts)
        return f"mt{n}"

    for track in reversed(tracks):
        if not video or track["kind"] not in VIDEO_TRACKS or track.get("hidden"):
            continue
        clips = sorted(track["clips"], key=lambda c: c["timeline_start"])
        for clip in clips:
            if clip["id"] in consumed:
                continue  # hace de máscara del clip de debajo
            built = build_layer(track, clip)
            if built is None:
                continue
            _label, chain = built
            matte = clip["id"] in matte_of
            blend = (clip.get("params") or {}).get("blend_mode")
            if blend and settings.alpha:
                warnings.append("Con transparencia, los modos de fusión se exportan como «normal».")
                blend = None
            incoming, going = transitions_by_clip.get(clip["id"]), outgoing.get(clip["id"])
            if incoming or going:
                if chain.alpha_effect or chain.masked or chain.mosaic or blend or matte:
                    raise VeditError(
                        "render.transition_conflict",
                        "Un clip con transición no puede tener máscara, máscara de pista, opacidad animada, mosaico de caras, "
                        "modo de fusión ni un efecto con transparencia (en la transición se verían las caras o cambiaría la "
                        "mezcla).",
                        clip["id"],
                    )
                lo = clip["timeline_start"] + (incoming.after if incoming else 0)
                hi = clip_end(clip) - (going.before if going else 0)
                enable = f"gte(t,{_expr(lo)})*lt(t,{_expr(hi)})"
            else:
                enable = f"between(t,{_expr(clip['timeline_start'])},{_expr(clip_end(clip))})"
            if matte:
                overlay(matted(f"cv{layers}", chain.pos, enable, clip), "x=0:y=0", enable, blend)
            else:
                overlay(f"cv{layers}", chain.pos, enable, blend)

            if incoming:  # el tramo de la transición (con el final del clip anterior y el principio de éste)
                tr = incoming
                cat = ctx.catalog
                xfade = cat.transition_filter(tr.plugin, tr.params, _secs(tr.duration))
                win_start = tr.cut - tr.before
                streams: list[str] = []
                for side, c in (("a", tr.prev), ("b", tr.clip)):
                    cm = media[c["media_id"]]
                    sp = speed_of(c)
                    if side == "a":
                        src = c["source_in"] + int((c["duration"] - tr.before) * sp)
                        lead = 0
                    else:
                        src = c["source_in"] - int(tr.before * sp)
                        lead = int(Fraction(-src) / sp) if src < 0 and sp > 0 else 0
                    span = int(tr.duration * sp) - (int(lead * sp) if side == "b" else 0)
                    seg_input = add_segment_input(c, cm, src, span if sp > 0 else F)
                    chain_f = _window_chain(c, cm, ctx, tr.duration)
                    pad = []
                    if lead > 0:
                        pad.append(f"tpad=start_mode=clone:start_duration={_secs(lead)}")
                    chain_f += [f"fps={fps_text}", *pad, f"tpad=stop_mode=clone:stop_duration={_secs(tr.duration)}",
                                f"trim=duration={_secs(tr.duration)}", "setpts=PTS-STARTPTS"]  # fmt: skip
                    label = f"tw{layers}{side}"
                    video_parts.append(f"[{seg_input}:v]{','.join(chain_f)}[{label}]")
                    streams.append(label)
                video_parts.append(
                    f"[{streams[0]}][{streams[1]}]{xfade},setpts=PTS+{_expr(win_start)}/TB,format=yuv420p[tr{layers}]"
                )
                overlay(f"tr{layers}", "x=0:y=0", f"gte(t,{_expr(win_start)})*lt(t,{_expr(win_start + tr.duration)})")
                transitions_used += 1

    # Audio: clips de vídeo con audio (si la pista no está en silencio) y clips de pistas de audio.
    audible_tracks = [t for t in tracks if not t.get("muted") and (not any_solo or t.get("solo"))] if audio else []
    for track in reversed(audible_tracks):
        if track["kind"] not in TRACK_ACCEPTS or not TRACK_ACCEPTS[track["kind"]]:
            continue
        for clip in sorted(track["clips"], key=lambda c: c["timeline_start"]):
            m = media[clip["media_id"]]
            if m["kind"] == "image" or not (m.get("probe") or {}).get("audio"):
                continue
            if (clip.get("params") or {}).get("mute_audio") or speed_of(clip) == 0:
                continue  # un fotograma congelado no tiene sonido
            # Los clips de vídeo ya tienen su entrada (se añadió arriba); se reutiliza.
            k = clip_input.get(clip["id"])
            clean = media.get((clip.get("params") or {}).get("audio_from") or "")
            if clean is not None:
                # Audio limpio por modelo: otro archivo con el mismo reloj que el audio del medio (mismo `source_in`).
                inputs.append(
                    ["-ss", _secs(clip["source_in"]), "-t", _secs(source_span(clip)), "-i", str(media_file(clean))]
                )
                k = len(inputs) - 1
            elif k is None:
                k = add_input(clip, m, for_audio=True)
            label = f"ca{len(audio_labels)}"
            lead = transitions_by_clip[clip["id"]].after if clip["id"] in transitions_by_clip else 0
            tail = outgoing[clip["id"]].before if clip["id"] in outgoing else 0
            audio_parts += _audio_statements(
                clip, track.get("volume_db", 0), sr, k, label, add_aux, lead, tail, track.get("pan", 0)
            )
            audio_labels.append(label)

    parts = []
    # El margen inicial se descarta en el grafo (antes de los subtítulos, la paleta del GIF y la sonoridad).
    vtrim = f"trim=start={_secs(lead_flicks)},setpts=PTS-STARTPTS," if lead_flicks else ""
    atrim = f",atrim=start_sample={round(Fraction(lead_flicks * sr, F))},asetpts=PTS-STARTPTS" if lead_flicks else ""
    # Con transparencia el lienzo es transparente y la salida lleva alfa: lo que no cubre ningún clip queda transparente.
    alpha = settings.alpha and video
    out_fmt = "yuva420p" if alpha else "yuv420p"
    if video:
        bg = "black@0" if alpha else "black"
        parts = [f"color=c={bg}:s={W}x{H}:r={fps_text}:d={_secs(total, floor=True)}{',format=yuva420p' if alpha else ''}[base]"]
        parts += video_parts + overlay_parts
        if settings.subtitles == "burn":
            # Subtítulos grabados en la imagen con libass (el mismo motor que la vista previa). Las rutas reales se
            # sustituyen al ejecutar (filter_script) porque el archivo ASS se escribe justo antes.
            parts.append(
                f"[{last}]{vtrim}ass=filename='{{ASS_PATH}}':fontsdir='{{FONTS_DIR}}',format={out_fmt},{OUTPUT_COLOR_TAGS}[vout]"
            )
        else:
            parts.append(f"[{last}]{vtrim}format={out_fmt},{OUTPUT_COLOR_TAGS}[vout]")
    has_audio = bool(audio_labels)
    if settings.container_kind == "audio" and not has_audio:
        raise VeditError("render.no_audio", "El montaje no tiene sonido: no hay nada que exportar como audio.")
    audio_graph = ""
    if has_audio:
        parts += audio_parts
        mix = "".join(f"[{label}]" for label in audio_labels)
        mix_stage = f"{mix}amix=inputs={len(audio_labels)}:duration=longest:normalize=0:dropout_transition=0{atrim}[amix]"
        parts.append(mix_stage)
        loud = "{LOUDNORM}" if settings.loudness_lufs is not None else ""
        parts.append(
            f"[amix]{loud}alimiter=limit=0.95:latency=1,apad=whole_dur={_secs(total - lead_flicks, floor=True)}[aout]"
        )
        audio_graph = ";\n".join([*audio_parts, mix_stage])

    plan = RenderPlan(
        inputs=inputs,
        filter_graph=";\n".join(parts),
        duration_flicks=total - lead_flicks,
        width=W,
        height=H,
        fps=fps,
        has_audio=has_audio,
        sample_rate=sr,
        settings=settings,
        summary={
            "video_layers": layers,
            "audio_clips": len(audio_labels),
            "inputs": len(inputs),
            "hdr_clips": hdr_clips,
            "scene_clips": len(scene_jobs),
            "transitions": transitions_used,
            "effects": effects_used,
            "warnings": warnings,
        },
        audio_graph=audio_graph,
        has_video=video,
        aux_files=aux_files,
        lut_files=lut_files,
        mask_files=mask_files,
        scene_jobs=scene_jobs,
    )
    _add_subtitles(plan, doc, settings, fonts_dir, cues)
    # Un segmento o un fotograma no llevan capítulos; un tramo exportado, los de sus marcadores (`markers`).
    if settings.chapters and (duration_flicks is None or markers is not None):
        found = doc["timeline"].get("markers") if markers is None else markers
        plan.chapters = chapters_from_markers(found or [], plan.duration_flicks)
        if not plan.chapters:
            raise VeditError(
                "render.no_chapters",
                "No hay marcadores en el tramo a exportar: añade uno por capítulo (tecla M)."
                if markers is not None
                else "No hay marcadores en la línea de tiempo: añade uno por capítulo (tecla M).",
            )
        plan.chapters_text = ffmetadata(plan.chapters)
    return plan


def _add_subtitles(
    plan: RenderPlan, doc: dict, settings: ExportSettings, fonts_dir: Path | None, cues: list[dict] | None = None
) -> None:
    """Prepara los textos de subtítulos (ASS, SRT y archivos independientes) a partir del montaje."""
    wanted = settings.subtitles != "none" or bool(settings.sidecars)
    if not wanted:
        return
    from ..captions import iso_639_2, normalize_style, project_cues, to_ass, to_srt, to_vtt

    cues = project_cues(doc) if cues is None else cues
    if not cues:
        raise VeditError(
            "render.no_captions",
            "No hay subtítulos visibles en lo que se va a exportar. Genera la transcripción o desactiva los subtítulos en la "
            "exportación.",
        )
    style = normalize_style(doc.get("caption_style"))
    plan.fonts_dir = fonts_dir or (get_paths().assets / "fonts")
    if settings.subtitles == "burn":
        plan.ass_text = to_ass(cues, style, plan.width, plan.height)
    if settings.subtitles == "track":
        plan.subtitle_track = True
        plan.srt_text = to_srt(cues, style)
        sets = doc.get("captions") or []
        plan.subtitle_language = iso_639_2(sets[0].get("language") if sets else None)
    for ext in settings.sidecars:
        if ext == "srt":
            plan.sidecars["srt"] = plan.srt_text or to_srt(cues, style)
        elif ext == "vtt":
            plan.sidecars["vtt"] = to_vtt(cues, style)
        elif ext == "ass":
            plan.sidecars["ass"] = plan.ass_text or to_ass(cues, style, plan.width, plan.height)
    plan.summary["subtitle_cues"] = len(cues)


__all__ = ["RenderPlan", "build_plan"]
