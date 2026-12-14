"""The clinic setup assistant grouped by app (Core 08, #324): each app's steps are one stage of the side panel."""

from __future__ import annotations

from typing import Any

from django import template
from django.apps import apps
from django.utils.translation import gettext

register = template.Library()


def _stage_label(app_label: str) -> str:
    # The patients' steps are the team and the registry; every other app is named as on the menu.
    if app_label == "med_patients":
        return gettext("Equipe e pacientes")
    try:
        return str(apps.get_app_config(app_label).verbose_name)
    except LookupError:
        return app_label


@register.filter
def setup_stages(flow: Any) -> dict[str, Any]:
    """The steps of ``setup_flow`` in stages, one per app in the order of its first step, with the progress.

    Each stage has ``number``, ``label``, ``steps`` (each with ``index`` in the stage), ``done``
    (how many of its steps), ``total``, ``complete`` and ``current`` (the step shown is in it).
    """
    stages: list[dict[str, Any]] = []
    by_app: dict[str, dict[str, Any]] = {}
    for step in getattr(flow, "steps", ()) or ():
        app_label = step.code.split(".", 1)[0]
        stage = by_app.get(app_label)
        if stage is None:
            stage = {"number": len(stages) + 1, "label": _stage_label(app_label), "steps": [], "done": 0}
            by_app[app_label] = stage
            stages.append(stage)
        stage["steps"].append({"step": step, "index": len(stage["steps"]) + 1})
        stage["done"] += int(step.done)
    current = None
    for stage in stages:
        stage["total"] = len(stage["steps"])
        stage["complete"] = stage["done"] == stage["total"]
        stage["current"] = any(item["step"].current for item in stage["steps"])
        if stage["current"]:
            current = {
                "stage": stage,
                "index": next(item["index"] for item in stage["steps"] if item["step"].current),
            }
    done = sum(stage["done"] for stage in stages)
    total = sum(stage["total"] for stage in stages)
    return {
        "stages": stages,
        "current": current,
        "done": done,
        "total": total,
        "percent": round(done * 100 / total) if total else 0,
    }
