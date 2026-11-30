"""Análisis de punta a punta de una transcripción: detectores → plan → (opcional) segunda opinión del modelo de lenguaje."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from vedit_ai.analysis import AnalysisConfig, FrameGrid, Transcript
from vedit_ai.llm import LLMProvider
from vedit_ai.llm import tasks as llm_tasks

from .build import build_plan, summarize
from .validate import ensure_valid

Progress = Callable[[float, str | None], None]
LLMFactory = Callable[[], AbstractContextManager[LLMProvider]]


def analyze(
    tr: Transcript,
    cfg: AnalysisConfig,
    grid: FrameGrid,
    *,
    silences: list[tuple[int, int]] | None,
    project_id: str,
    project_version: int = 0,
    llm_factory: LLMFactory | None = None,
    insights: bool = False,
    request: str | None = None,
    analysis: dict | None = None,
    progress: Progress = lambda _f, _m=None: None,
) -> dict:
    """Devuelve un EditPlan validado.

    `llm_factory` abre (y al salir cierra) el modelo de lenguaje; solo se invoca si hay casos dudosos que consultar o
    se pidió un resumen. Sin él, el plan es puramente determinista y sigue siendo completo."""
    plan = build_plan(
        tr,
        cfg,
        grid,
        silences=silences,
        project_id=project_id,
        project_version=project_version,
        request=request,
        analysis=analysis,
    )
    if llm_factory is None:
        return plan
    doubtful = llm_tasks.doubtful_ops(plan, cfg.min_confidence, limit=cfg.llm_max_items) if cfg.use_llm else []
    want_insights = insights and bool(tr.words)
    if not doubtful and not want_insights:
        plan["analysis"]["llm"] = {"asked": 0, "applied": 0, "skipped": "No había casos dudosos que consultar."}
        return plan
    with llm_factory() as llm:
        stats: dict = {"asked": len(doubtful), "applied": 0}
        if doubtful:
            decisions = llm_tasks.classify(llm, doubtful, lambda f, m=None: progress(f * 0.7, m))
            stats["applied"] = llm_tasks.apply_decisions(plan, decisions, cfg.review_below)
        if want_insights:
            plan["insights"] = llm_tasks.outline(llm, tr, lambda f, m=None: progress(0.7 + f * 0.3, m))
        plan["analysis"]["llm"] = {**llm.stats(), **stats}
    plan["analysis"]["summary"] = summarize(plan, cfg.review_below)
    ensure_valid(plan, tr, grid.frame)
    return plan
