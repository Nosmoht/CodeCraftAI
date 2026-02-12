from __future__ import annotations

from typing import Any


def choose_model_plan(
    spec: dict[str, Any],
    use_cloud_reasoning: bool,
    cloud_daily_budget_usd: float,
    local_chat_model: str,
    local_reasoning_model: str,
    local_embed_model: str,
    cloud_chat_model: str,
) -> dict[str, str]:
    complexity = str(spec.get("complexity", "medium")).lower()
    project_type = str(spec.get("project_type", "software")).lower()

    use_cloud = use_cloud_reasoning and cloud_daily_budget_usd > 0 and complexity in {"medium", "large"}
    if project_type == "game" and complexity == "large":
        use_cloud = use_cloud_reasoning and cloud_daily_budget_usd > 0

    route = "cloud" if use_cloud else "local"
    reasoning_model = cloud_chat_model if use_cloud else local_reasoning_model

    return {
        "route": route,
        "chat_model": local_chat_model,
        "reasoning_model": reasoning_model,
        "embedding_model": local_embed_model,
        "cloud_chat_model": cloud_chat_model,
    }


def step_model(action_type: str, model_plan: dict[str, str]) -> str:
    if action_type in {"repo_write", "implement_code"}:
        return model_plan["reasoning_model"]
    if action_type in {"ci_run", "repo_branch_create", "repo_push", "repo_pr_create", "repo_clone", "repo_create"}:
        return model_plan["chat_model"]
    if action_type == "artifact_publish":
        return model_plan["chat_model"]
    return model_plan["chat_model"]


def required_local_models(model_plan: dict[str, str]) -> list[str]:
    # Always keep the local embedding + chat models available.
    # If route is local, reasoning model must also exist locally.
    models = {model_plan["chat_model"], model_plan["embedding_model"]}
    if model_plan.get("route") == "local":
        models.add(model_plan["reasoning_model"])
    return sorted(models)
