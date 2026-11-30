"""Capítulos a partir de los marcadores de la línea de tiempo (Fase 10b).

- En el archivo exportado (MP4, MOV y MKV): metadatos de capítulo (formato FFMETADATA de FFmpeg) que los reproductores
  muestran para saltar entre partes.
- En la imagen (opcional): una barra de progreso dividida en capítulos con el título del capítulo actual, como escena del
  motor de gráficos (se dibuja igual en la vista previa y en la exportación).

Cada marcador abre un capítulo que dura hasta el siguiente. Si el primero no está al principio, se añade «Inicio» en 0
(algunos reproductores exigen que el primer capítulo empiece en 0). Los marcadores a menos de 1 s del anterior se ignoran:
un capítulo tan corto no sirve para navegar.
"""

from __future__ import annotations

from vedit_core import timebase as tb

F = tb.FLICKS_PER_SECOND
MIN_CHAPTER = F  # 1 s
CHAPTER_CONTAINERS = ("mp4", "mov", "mkv")


def chapters_from_markers(markers: list[dict], total: int) -> list[dict]:
    """[{start, end, title}] en flicks, contiguos y cubriendo [0, total). Sin marcadores, ninguno."""
    points: list[tuple[int, str]] = []
    for m in sorted(markers or [], key=lambda m: m["time"]):
        t = m["time"]
        if not 0 <= t < total:
            continue
        title = (m.get("name") or "").strip() or f"Capítulo {len(points) + 1}"
        if not points:
            if t < MIN_CHAPTER:  # un marcador al principio abre el primer capítulo
                points.append((0, title))
                continue
            points.append((0, "Inicio"))
        if t - points[-1][0] >= MIN_CHAPTER:
            points.append((t, title))
    while len(points) > 1 and total - points[-1][0] < MIN_CHAPTER:
        points.pop()
    return [{"start": s, "end": points[k + 1][0] if k + 1 < len(points) else total, "title": t}
            for k, (s, t) in enumerate(points)]  # fmt: skip


def _escape(text: str) -> str:
    """Escapado de FFMETADATA: «=», «;», «#», «\\» y saltos de línea van precedidos de una barra invertida."""
    out = text.replace("\\", "\\\\")
    for ch in "=;#":
        out = out.replace(ch, "\\" + ch)
    return out.replace("\n", "\\\n")


def ffmetadata(chapters: list[dict]) -> str:
    lines = [";FFMETADATA1"]
    for c in chapters:
        lines += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={round(c['start'] * 1000 / F)}",
                  f"END={round(c['end'] * 1000 / F)}", f"title={_escape(c['title'])}"]  # fmt: skip
    return "\n".join(lines) + "\n"


def chapter_bar_scene(chapters: list[dict], total: int, *, color: str = "#ffffff", font: str = "Montserrat") -> dict:
    """Escena de la barra de capítulos: un tramo por capítulo (con una separación), el avance que crece de 0 al ancho
    total a lo largo del montaje y el título del capítulo actual encima."""
    left, width, y, height, gap = 0.03, 0.94, 0.965, 0.008, 0.003
    nodes: list[dict] = []
    for i, c in enumerate(chapters):
        x0 = left + width * c["start"] / total
        w = max(0.0, width * (c["end"] - c["start"]) / total - (gap if i + 1 < len(chapters) else 0))
        nodes.append({"id": f"tramo{i}", "type": "shape", "shape": "rect", "x": x0, "y": y, "ax": 0, "width_frac": w,
                      "height": height, "fill": color + "55"})  # fmt: skip
        nodes.append({"id": f"titulo{i}", "type": "text", "text": c["title"][:120], "font": font, "style": "Bold",
                      "color": color, "size": 0.03, "x": left, "y": y - 0.03, "ax": 0, "align": "left",
                      "start": c["start"], "end": c["end"], "shadow": {"color": "#000000", "blur": 0.004}})  # fmt: skip
    nodes.append({"id": "avance", "type": "shape", "shape": "rect", "x": left, "y": y, "ax": 0, "height": height,
                  "fill": color, "width_frac": 0.0,
                  "keys": {"width_frac": [{"t": 0, "v": 0.0}, {"t": total, "v": width}]}})  # fmt: skip
    return {"schema_version": 1, "name": "Barra de capítulos", "nodes": nodes}
