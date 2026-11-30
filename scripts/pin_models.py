"""Genera config/models.json: fija la revisión exacta, el tamaño y el SHA-256 de cada archivo de cada modelo.

Solo se ejecuta al AÑADIR o ACTUALIZAR un modelo del catálogo (nunca durante el uso normal). Consulta la API de
Hugging Face (metadatos) y descarga únicamente los archivos pequeños que no son LFS (configuración y tokenizador,
unos pocos MB) para calcular su hash; el archivo grande del modelo (model.bin) se toma del hash LFS publicado
y NO se descarga aquí.

Uso:  .\\.venv\\Scripts\\python.exe scripts\\pin_models.py
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "config" / "models.json"
SKIP = {"README.md", ".gitattributes"}

CATALOG = [
    {
        "id": "whisper-small",
        "kind": "asr",
        "name": "Whisper small (multilingüe)",
        "family": "whisper",
        "version": "small",
        "repo": "Systran/faster-whisper-small",
        "license": "MIT",
        "languages": "~99 idiomas, español incluido",
        "devices": ["gpu", "cpu"],
        "est_vram_mb": 900,
        "est_ram_mb": 1200,
        "quality": "Buena en voz clara; comete más errores que large-v3-turbo con ruido, acentos marcados o jerga técnica.",
        "limitations": "Puede inventar texto en silencios o música (se mitiga con detección de voz). Marcas por palabra con "
        "error de ±0,1–0,3 s.",
        "role": "Rápido y ligero; recomendado en CPU.",
        "upstream": "https://huggingface.co/Systran/faster-whisper-small (conversión a CTranslate2 de openai/whisper-small)",
    },
    {
        "id": "whisper-large-v3-turbo",
        "kind": "asr",
        "name": "Whisper large-v3-turbo (multilingüe)",
        "family": "whisper",
        "version": "large-v3-turbo",
        "repo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
        "license": "MIT",
        "languages": "~99 idiomas, español incluido",
        "devices": ["gpu", "cpu"],
        "est_vram_mb": 2500,
        "est_ram_mb": 3000,
        "quality": "La mejor del catálogo: más precisa en español, con puntuación y nombres propios.",
        "limitations": "Más lento que small, sobre todo en CPU. Puede inventar texto en silencios o música (se mitiga con "
        "detección de voz). Marcas por palabra con error de ±0,1–0,3 s.",
        "role": "Recomendado en GPU.",
        "upstream": "https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo (conversión de openai/whisper-large-v3-turbo)",
    },
    {
        "id": "qwen3-8b-q4km",
        "kind": "llm",
        "name": "Qwen3 8B (GGUF Q4_K_M)",
        "family": "qwen3",
        "version": "8B Q4_K_M",
        "repo": "Qwen/Qwen3-8B-GGUF",
        "include": ["Qwen3-8B-Q4_K_M.gguf", "LICENSE"],
        "license": "Apache-2.0",
        "languages": "Multilingüe (español incluido)",
        "devices": ["gpu", "cpu"],
        "est_vram_mb": 6300,
        "est_ram_mb": 6500,
        "quality": "Buen español y salida estructurada fiable. Razona mejor que el de 4B para decidir si una muletilla o una "
        "repetición es un error o parte del discurso.",
        "limitations": "Puede equivocarse: todas sus propuestas se revisan y nunca edita por sí solo. Contexto limitado "
        "(se analiza por bloques). Con la GPU de 8 GB no cabe a la vez que Whisper: se cargan por turnos.",
        "role": "Clasificación de muletillas dudosas, resúmenes y títulos. Recomendado en GPU.",
        "upstream": "https://huggingface.co/Qwen/Qwen3-8B-GGUF (cuantización oficial de Qwen/Qwen3-8B)",
    },
    {
        "id": "qwen3-4b-q4km",
        "kind": "llm",
        "name": "Qwen3 4B (GGUF Q4_K_M)",
        "family": "qwen3",
        "version": "4B Q4_K_M",
        "repo": "Qwen/Qwen3-4B-GGUF",
        "include": ["Qwen3-4B-Q4_K_M.gguf", "LICENSE"],
        "license": "Apache-2.0",
        "languages": "Multilingüe (español incluido)",
        "devices": ["gpu", "cpu"],
        "est_vram_mb": 3400,
        "est_ram_mb": 3600,
        "quality": "Más rápido y ligero; algo peor en matices del español y en casos ambiguos.",
        "limitations": "Puede equivocarse: todas sus propuestas se revisan. Contexto limitado.",
        "role": "Alternativa ligera, útil en CPU.",
        "upstream": "https://huggingface.co/Qwen/Qwen3-4B-GGUF (cuantización oficial de Qwen/Qwen3-4B)",
    },
]

# Herramientas que no son modelos pero se descargan y verifican igual: el servidor de llama.cpp (MIT) y las DLL del
# entorno de ejecución de CUDA 12.4 que NVIDIA permite redistribuir con él (cudart).
RELEASE = {
    "tag": "b11641",
    "repo": "ggml-org/llama.cpp",
    "assets": ["llama-b11641-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip"],
    "entry": {
        "id": "llama-cpp-b11641-cuda12",
        "kind": "runtime",
        "name": "llama.cpp b11641 (servidor de modelos de lenguaje, CUDA 12.4)",
        "family": "llama.cpp",
        "version": "b11641",
        "license": "MIT (llama.cpp); DLL de CUDA: licencia de NVIDIA CUDA Toolkit",
        "devices": ["gpu", "cpu"],
        "unpacked_bytes": 1_600_000_000,
        "verify_paths": ["llama-server.exe", "cudart64_12.dll"],
        "quality": "Motor que ejecuta los modelos de lenguaje en local. Compatible con la GTX 1080 (arquitectura Pascal).",
        "limitations": "Versión fijada; se actualiza solo a mano. Las DLL de CUDA son propiedad de NVIDIA.",
        "role": "Necesario para cualquier modelo de lenguaje.",
        "upstream": "https://github.com/ggml-org/llama.cpp/releases/tag/b11641",
    },
}


# Modelos pequeños de la Fase 9b que se descargan de una URL fija (sin Hugging Face). Como el servidor no publica el
# SHA-256 de todos (el repositorio de OpenCV usa Git LFS), se calcula una vez al fijarlos y queda escrito en el catálogo.
GH = "https://github.com"
DIRECT = [
    {
        "id": "yunet-2023mar",
        "kind": "vision",
        "name": "YuNet (detección de caras, OpenCV Zoo 2023-mar)",
        "family": "YuNet",
        "version": "2023mar",
        "license": "MIT",
        "devices": ["cpu"],
        "est_ram_mb": 200,
        "quality": "Detector de caras ligero (232 KB) con 5 puntos de referencia; corre en CPU con OpenCV a decenas de fotogramas por segundo.",
        "limitations": "Detecta caras frontales y de tres cuartos; falla con caras muy pequeñas, de perfil o tapadas.",
        "role": "Reencuadre automático por caras (vertical 9:16, seguimiento del hablante).",
        "upstream": "https://github.com/opencv/opencv_zoo/tree/f12e12798e8314f7c074a6656816c048dcc95b7a/models/face_detection_yunet",
        "revision": "f12e12798e8314f7c074a6656816c048dcc95b7a",
        "files": [
            {
                "name": "face_detection_yunet_2023mar.onnx",
                "url": f"{GH}/opencv/opencv_zoo/raw/f12e12798e8314f7c074a6656816c048dcc95b7a/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
            }
        ],
    },
    {
        "id": "deepfilternet3-0.5.6",
        "kind": "denoise",
        "name": "DeepFilterNet3 (reducción de ruido, deep-filter 0.5.6)",
        "family": "DeepFilterNet",
        "version": "0.5.6",
        "license": "MIT o Apache-2.0 (a elección)",
        "devices": ["cpu"],
        "est_ram_mb": 300,
        "quality": "Elimina ruido de fondo del habla en tiempo real en CPU, con muy poca distorsión de la voz.",
        "limitations": "Pensado para voz: la música y los efectos que no sean voz se atenúan. Trabaja a 48 kHz.",
        "role": "Reducción de ruido por modelo del audio de un clip.",
        "upstream": "https://github.com/Rikorose/DeepFilterNet/releases/tag/v0.5.6",
        "revision": "v0.5.6",
        "files": [
            {
                "name": "deep-filter-0.5.6-x86_64-pc-windows-msvc.exe",
                "url": f"{GH}/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-x86_64-pc-windows-msvc.exe",
            }
        ],
    },
    {
        "id": "diarization-pyannote3-campplus",
        "kind": "diarization",
        "name": "Diarización (pyannote segmentation 3.0 + CAM++ de 3D-Speaker, vía sherpa-onnx)",
        "family": "pyannote + 3D-Speaker",
        "version": "segmentation-3.0 / campplus zh-en advanced",
        "license": "MIT (segmentación pyannote 3.0); Apache-2.0 (CAM++ de 3D-Speaker)",
        "languages": "Independiente del idioma (probado con español)",
        "devices": ["cpu"],
        "est_ram_mb": 500,
        "quality": "Separa los turnos de habla de varias voces y los agrupa por hablante; corre en CPU más rápido que el tiempo real.",
        "limitations": "Hasta unos 4-8 hablantes con fiabilidad; las voces que se pisan se asignan a una sola; voces muy parecidas se pueden fundir.",
        "role": "Etiquetar quién habla en cada frase (subtítulos por hablante, cortes por hablante).",
        "upstream": "https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-segmentation-models",
        "revision": "sherpa-onnx-models-2024",
        "files": [
            {
                "name": "sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
                "url": f"{GH}/k2-fsa/sherpa-onnx/releases/download/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
                "extract": True,
            },
            {
                "name": "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
                "url": f"{GH}/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
            },
        ],
        "unpacked_bytes": 20_000_000,
        "verify_paths": ["sherpa-onnx-pyannote-segmentation-3-0/model.onnx"],
    },
]


def pin_direct(entry: dict) -> dict:
    files = []
    for f in entry["files"]:
        digest, size = sha256_url(f["url"])
        files.append({**f, "size": size, "sha256": digest})
        print(f"  {entry['id']}: {f['name']} {size:,} bytes sha256={digest[:12]}…")
    out = {k: v for k, v in entry.items() if k not in ("revision", "files")}
    out.update(
        source={"type": "url", "revision": entry["revision"]},
        files=[{k: f[k] for k in ("name", "size", "sha256", "url", "extract") if k in f} for f in files],
        download_bytes=sum(f["size"] for f in files),
    )
    return out


def get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read())


def sha256_url(url: str) -> tuple[str, int]:
    h, n = hashlib.sha256(), 0
    with urllib.request.urlopen(url, timeout=120) as r:
        while block := r.read(1 << 20):
            h.update(block)
            n += len(block)
    return h.hexdigest(), n


def pin(entry: dict) -> dict:
    info = get_json(f"https://huggingface.co/api/models/{entry['repo']}?blobs=true")
    revision = info["sha"]
    files = []
    for sib in info["siblings"]:
        name = sib["rfilename"]
        if name in SKIP or (entry.get("include") and name not in entry["include"]):
            continue
        lfs = (sib.get("lfs") or {}).get("sha256")
        if lfs:
            digest, size = lfs, sib["size"]
        else:
            digest, size = sha256_url(f"https://huggingface.co/{entry['repo']}/resolve/{revision}/{name}")
        files.append({"name": name, "size": size, "sha256": digest})
        print(f"  {entry['id']}: {name} {size:,} bytes sha256={digest[:12]}…")
    declared = (info.get("cardData") or {}).get("license")
    if declared and declared.lower() != entry["license"].lower():
        sys.exit(f"La licencia declarada ({declared}) no coincide con la del catálogo ({entry['license']})")
    out = {k: v for k, v in entry.items() if k not in ("repo", "include")}
    out.update(
        source={"type": "huggingface", "repo": entry["repo"], "revision": revision},
        files=files,
        download_bytes=sum(f["size"] for f in files),
    )
    return out


def pin_release() -> dict:
    """Fija el servidor de llama.cpp: URL, tamaño y SHA-256 de cada archivo, tomados de los metadatos de la release."""
    rel = get_json(f"https://api.github.com/repos/{RELEASE['repo']}/releases/tags/{RELEASE['tag']}")
    by_name = {a["name"]: a for a in rel["assets"]}
    files = []
    for name in RELEASE["assets"]:
        asset = by_name[name]
        digest = (asset.get("digest") or "").removeprefix("sha256:")
        if len(digest) != 64:
            sys.exit(f"La release no publica el SHA-256 de {name}")
        files.append(
            {
                "name": name,
                "size": asset["size"],
                "sha256": digest,
                "url": asset["browser_download_url"],
                "extract": True,
            }
        )
        print(f"  {name} {asset['size']:,} bytes sha256={digest[:12]}…")
    out = dict(RELEASE["entry"])
    out.update(
        source={"type": "url", "revision": RELEASE["tag"]},
        files=files,
        download_bytes=sum(f["size"] for f in files),
    )
    return out


def main() -> None:
    """Sin argumentos, solo añade lo que falta (no cambia la revisión de modelos ya instalados). `--all` rehace todo."""
    existing = json.loads(OUT.read_text(encoding="utf-8"))["models"] if OUT.is_file() else []
    keep = {} if "--all" in sys.argv else {m["id"]: m for m in existing}
    for e in CATALOG:
        if e["id"] not in keep:
            keep[e["id"]] = pin(e)
    if RELEASE["entry"]["id"] not in keep:
        keep[RELEASE["entry"]["id"]] = pin_release()
    for e in DIRECT:
        if e["id"] not in keep:
            keep[e["id"]] = pin_direct(e)
    OUT.write_text(
        json.dumps({"schema_version": 1, "models": list(keep.values())}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Escrito {OUT}")


if __name__ == "__main__":
    main()
