"""Construcción del EditPlan a partir de los detectores. La IA propone; nada se aplica aquí."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from vedit_ai.analysis import (
    AnalysisConfig,
    FrameGrid,
    Transcript,
    detect_word_candidates,
    plan_pauses,
    word_range,
)

from .validate import ensure_valid

F = 705_600_000

CATEGORY_LABEL = {
    "silence": "Pausa",
    "filler": "Muletilla",
    "repetition": "Repetición",
    "false_start": "Falso arranque",
}


def _round(x: float) -> float:
    return round(max(0.0, min(1.0, x)), 3)


def _op(
    media_id: str,
    start: int,
    end: int,
    category: str,
    kind: str,
    confidence: float,
    reason: str,
    cfg: AnalysisConfig,
    params: dict,
    notes: list[str],
) -> dict:
    params = {**params, "kind": kind, "needs_review": confidence < cfg.review_below, "notes": notes}
    return {
        "id": "",
        "op": "remove_range",
        "source_ref": {"media_id": media_id, "start": start, "end": end},
        "params": params,
        "category": category,
        "reason": reason,
        "confidence": _round(confidence),
        "depends_on": [],
        "origin": "ai_suggested",
        "status": "proposed",
    }


def build_operations(
    tr: Transcript, cfg: AnalysisConfig, grid: FrameGrid, silences: list[tuple[int, int]] | None
) -> list[dict]:
    media_id = tr.media_id
    ops: list[dict] = []
    word_ops: list[tuple[dict, range]] = []
    for c in detect_word_candidates(tr, cfg):
        rng = word_range(tr, c.first, c.last, grid, silences)
        if rng is None:
            continue
        before, after = tr.context(c.first, c.last)
        op = _op(
            media_id,
            rng[0],
            rng[1],
            c.category,
            c.kind,
            c.confidence,
            c.reason,
            cfg,
            {
                "text": tr.text(c.first, c.last),
                "first_word": c.first,
                "last_word": c.last,
                "word_ids": [tr.words[i].id for i in c.span],
                "context_before": before,
                "context_after": after,
            },
            list(c.notes),
        )
        word_ops.append((op, c.span))
        ops.append(op)

    if cfg.pauses:
        assumed = {i for op, span in word_ops if op["confidence"] >= cfg.review_below for i in span}
        for p in plan_pauses(tr, assumed, silences, cfg, grid):
            if p.confidence < cfg.min_confidence:
                continue
            first = p.prev_word if p.prev_word is not None else -1
            last = p.next_word if p.next_word is not None else len(tr.words)
            op = _op(
                media_id,
                p.start,
                p.end,
                "silence",
                p.kind,
                p.confidence,
                p.reason,
                cfg,
                {
                    "text": "",
                    "prev_word": p.prev_word,
                    "next_word": p.next_word,
                    "context_before": tr.text(max(0, first - 8), first) if first >= 0 else "",
                    "context_after": tr.text(last, min(len(tr.words) - 1, last + 7)) if last < len(tr.words) else "",
                    "duration_s": round((p.end - p.start) / F, 3),
                },
                list(p.notes),
            )
            op["_depends_words"] = p.removed_words
            ops.append(op)

    ops.sort(key=lambda o: (o["source_ref"]["start"], o["source_ref"]["end"]))
    # Sin solapes: cada cambio empieza donde acaba el anterior como pronto (los ajustes a fotograma pueden rozarse).
    final: list[dict] = []
    for op in ops:
        ref = op["source_ref"]
        if final and ref["start"] < final[-1]["source_ref"]["end"]:
            ref["start"] = final[-1]["source_ref"]["end"]
        if ref["end"] - ref["start"] < grid.frame:
            continue
        final.append(op)
    for n, op in enumerate(final, 1):
        op["id"] = f"op{n:03d}"
    owner = {i: op["id"] for op, span in word_ops if op in final for i in span}
    for op in final:
        deps = sorted({owner[i] for i in op.pop("_depends_words", []) if i in owner})
        op["depends_on"] = deps
        if op["category"] != "silence" and "duration_s" not in op["params"]:
            op["params"]["duration_s"] = round((op["source_ref"]["end"] - op["source_ref"]["start"]) / F, 3)
    return final


def summarize(plan: dict, review_below: float) -> dict:
    ops = plan["operations"]
    out: dict = {"operations": len(ops), "by_category": {}, "seconds_by_category": {}}
    for op in ops:
        cat = op["category"]
        secs = (op["source_ref"]["end"] - op["source_ref"]["start"]) / F
        out["by_category"][cat] = out["by_category"].get(cat, 0) + 1
        out["seconds_by_category"][cat] = round(out["seconds_by_category"].get(cat, 0.0) + secs, 2)
    total = sum(out["seconds_by_category"].values())
    out["removed_seconds"] = round(total, 2)
    out["needs_review"] = sum(1 for o in ops if o["confidence"] < review_below)
    out["confident_seconds"] = round(
        sum((o["source_ref"]["end"] - o["source_ref"]["start"]) / F for o in ops if o["confidence"] >= review_below), 2
    )
    return out


def build_plan(
    tr: Transcript,
    cfg: AnalysisConfig,
    grid: FrameGrid,
    *,
    silences: list[tuple[int, int]] | None,
    project_id: str,
    project_version: int = 0,
    request: str | None = None,
    analysis: dict | None = None,
    plan_id: str | None = None,
) -> dict:
    ops = build_operations(tr, cfg, grid, silences)
    plan = {
        "schema_version": 1,
        "id": plan_id or uuid.uuid4().hex[:12],
        "project_id": project_id,
        "project_version": project_version,
        "created_at": datetime.now(UTC).isoformat(),
        "media_id": tr.media_id,
        "profile": cfg.preset,
        "operations": ops,
        "analysis": {
            "config": cfg.to_dict(),
            "words": len(tr.words),
            "duration_s": round(tr.duration / F, 2),
            "audio_confirmed": silences is not None,
            "llm": None,
            **(analysis or {}),
        },
        "insights": {},
        "applied": None,
    }
    if request:
        plan["request"] = request
    zones = tr.suspect_ranges()
    if zones:
        plan["analysis"]["warnings"] = [
            f"Se ignoraron {len(zones)} tramo(s) de la transcripción que parecen un error del modelo de voz "
            f"(texto repetido en bucle o palabras de milisegundos), en: "
            + ", ".join(f"{s / F:.1f}–{e / F:.1f} s" for s, e in zones[:8])
            + ". Ahí no se propone ningún corte; revisa ese fragmento a mano."
        ]
        plan["analysis"]["suspect_ranges"] = [[s, e] for s, e in zones]
    plan["analysis"]["summary"] = summarize(plan, cfg.review_below)
    ensure_valid(plan, tr, grid.frame)
    return plan
