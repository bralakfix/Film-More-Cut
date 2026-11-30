"""Vista previa del estilo de subtítulos (etapa 8 original del plan A–H, F): `POST /api/captions/ass-preview`.

El ASS de la muestra sale de `to_ass` con el lienzo del proyecto (lo mismo que se exporta) y no cambia nada: ni el
proyecto, ni su versión, ni el historial, ni la memoria de preferencias."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vedit_backend.app import TOKEN_HEADER, create_app
from vedit_backend.settings import Settings
from vedit_backend.subtitles import SubtitleService, sample_cues
from vedit_core.capabilities import CapabilityRegistry
from vedit_engine.captions import normalize_style, to_ass

H = {TOKEN_HEADER: "t"}
URL = "/api/captions/ass-preview"


@pytest.fixture
def setup(tmp_path):
    data = tmp_path / "datos"
    app = create_app(Settings(token="t", data_dir=data, models_dir=tmp_path / "modelos"), registry=CapabilityRegistry())
    with TestClient(app) as client:
        yield client, data


def new_project(client, width, height):
    r = client.post(
        "/api/projects",
        json={"name": f"muestra {width}x{height}", "settings": {"width": width, "height": height}},
        headers=H,
    )
    assert r.status_code == 200, r.text


def snapshot(client, data: Path):
    """Todo lo que la vista previa no debe tocar: documento, versión, historial y memoria de preferencias."""
    state = client.get("/api/project", headers=H).json()
    history = client.get("/api/project/history", headers=H).json()["history"]
    memory = data / "memory"
    files = (
        {
            str(p.relative_to(memory)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(memory.rglob("*"))
            if p.is_file()
        }
        if memory.is_dir()
        else {}
    )
    return state["version"], state["document"], history, files


def preview(client, style, text):
    return client.post(URL, json={"style": style, "text": text}, headers=H)


def test_the_sample_is_to_ass_with_the_project_canvas_and_changes_nothing(setup):
    client, data = setup
    new_project(client, 1920, 1080)
    style = {**normalize_style({}), "font": "Anton", "size": 7, "mode": "highlight", "box": True, "position": "top"}
    before = snapshot(client, data)
    r = preview(client, style, "Hola a todos los presentes")
    assert r.status_code == 200, r.text
    body = r.json()
    cues = sample_cues("Hola a todos los presentes", SubtitleService.SAMPLE_START_S, SubtitleService.SAMPLE_END_S)
    assert body["ass"] == to_ass(cues, normalize_style(style), 1920, 1080)
    assert (body["width"], body["height"]) == (1920, 1080)
    assert body["loop_seconds"] > SubtitleService.SAMPLE_END_S  # hay un hueco al final del bucle
    # Resaltado: un evento por palabra; caja: BorderStyle 3; arriba: alineación 8.
    assert body["ass"].count("Dialogue:") == 5 and ",3," in body["ass"] and "Anton" in body["ass"]
    assert snapshot(client, data) == before


def test_the_sample_header_is_the_one_the_project_exports_with_the_same_style(setup):
    client, _ = setup
    new_project(client, 1080, 1920)
    style = {
        **normalize_style({}),
        "font": "Anton",
        "size": 6,
        "outline": 0.2,
        "shadow": 0.1,
        "shadow_color": "#336699",
    }
    sample = preview(client, style, "Una frase de prueba").json()["ass"]
    assert (
        client.post("/api/project/captions/style", json={"style": style, "replace": True}, headers=H).status_code == 200
    )
    project_ass = client.get(
        "/api/project/captions/ass", headers=H
    ).text  # el proyecto no tiene subtítulos: solo cabecera
    assert sample.startswith(project_ass)
    assert "PlayResX: 1080" in sample and "PlayResY: 1920" in sample


def test_vertical_and_horizontal_canvases_wrap_like_the_export(setup):
    client, _ = setup
    text = "Esta es una frase bastante larga para comprobar cómo se reparten las líneas"
    style = {**normalize_style({}), "size": 7, "max_chars": 42, "max_lines": 2}
    asses = {}
    for w, h in ((1920, 1080), (1080, 1920)):
        new_project(client, w, h)
        asses[(w, h)] = preview(client, style, text).json()["ass"]
        assert asses[(w, h)] == to_ass(
            sample_cues(text, SubtitleService.SAMPLE_START_S, SubtitleService.SAMPLE_END_S), style, w, h
        )
    # En vertical caben menos caracteres por línea (fit_style), así que hay más saltos.
    assert asses[(1080, 1920)].count("\\N") > asses[(1920, 1080)].count("\\N")


def test_text_edge_cases(setup):
    client, data = setup
    new_project(client, 1280, 720)
    style = normalize_style({})
    before = snapshot(client, data)
    empty = preview(client, style, "   ").json()
    assert "Dialogue:" not in empty["ass"] and "[Events]" in empty["ass"]
    accents = preview(client, style, "Ñandú, acción y pingüino: ¿qué tal?").json()["ass"]
    assert "Ñandú, acción y pingüino: ¿qué tal?" in accents
    special = preview(client, style, r"llaves {\b1} y barra \ invertida").json()["ass"]
    # Las llaves no pueden abrir etiquetas ASS y la barra invertida se dobla (igual que en la exportación).
    assert "{\\b1}" not in special and "(\\\\b1)" in special and "\\\\ invertida" in special
    too_long = preview(client, style, "x" * (SubtitleService.SAMPLE_MAX_CHARS + 1))
    assert too_long.status_code == 400 and too_long.json()["code"] == "captions.preview_text"
    assert snapshot(client, data) == before


def test_an_invalid_style_is_rejected_with_its_field_and_changes_nothing(setup):
    client, data = setup
    new_project(client, 1920, 1080)
    before = snapshot(client, data)
    for bad in ({"font": "Comic Sans"}, {"size": 99}, {"color": "rojo"}, {"position": "izquierda"}, {"nope": 1}):
        r = preview(client, {**normalize_style({}), **bad}, "Hola")
        assert r.status_code == 400, bad
        assert r.json()["code"] == "captions.bad_style" and r.json()["user_message"]
    assert snapshot(client, data) == before


def test_without_a_project_it_says_so(setup):
    client, _ = setup
    r = preview(client, normalize_style({}), "Hola")
    assert r.status_code == 409 and r.json()["code"] == "project.none"


def test_sample_cues_spread_the_words_evenly():
    assert sample_cues("", 0, 1) == []
    [cue] = sample_cues("uno dos tres", 0.0, 3.0)
    starts = [w["start"] for w in cue["words"]]
    assert cue["text"] == "uno dos tres" and starts == sorted(starts)
    assert cue["words"][0]["start"] == cue["start"] and cue["words"][-1]["end"] == cue["end"]
