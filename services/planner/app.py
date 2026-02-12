from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

app = FastAPI(title="fabric-planner", version="0.1.0")


class CreatePlanRequest(BaseModel):
    spec_id: str
    spec: dict[str, Any] = Field(default_factory=dict)


class PlanResponse(BaseModel):
    plan_id: str
    engine_choice: str
    milestones: list[dict[str, Any]]
    risks: list[str]


def choose_engine(spec: dict[str, Any]) -> str:
    request_text = str(spec.get("request_text", "")).lower()
    project_type = spec.get("project_type", "software")

    if project_type != "game":
        if "api" in request_text:
            return "python-fastapi"
        return "typescript-node"

    if any(k in request_text for k in ["3d", "realistisch", "open world", "fps", "rpg"]):
        return "unreal-engine"
    if any(k in request_text for k in ["2d", "pixel", "platformer", "roguelike"]):
        return "godot-4"
    return "godot-4"


def build_milestones(spec: dict[str, Any]) -> list[dict[str, Any]]:
    complexity = spec.get("complexity", "medium")

    if complexity == "small":
        return [
            {
                "name": "M1 Core Feature",
                "tasks": ["scaffold_project", "implement_core_logic", "basic_ui"],
                "acceptance": ["core feature works", "manual smoke test passes"],
            },
            {
                "name": "M2 Quality",
                "tasks": ["add_tests", "fix_failures", "package_demo"],
                "acceptance": ["tests green", "demo build available"],
            },
        ]

    if complexity == "large":
        return [
            {
                "name": "M1 Vertical Slice",
                "tasks": ["core_loop_prototype", "placeholder_assets", "first_playable"],
                "acceptance": ["playable vertical slice", "feedback checklist complete"],
            },
            {
                "name": "M2 Core Systems",
                "tasks": ["save_load", "progression", "ai_basics"],
                "acceptance": ["core systems integrated", "regression tests green"],
            },
            {
                "name": "M3 Content Pipeline",
                "tasks": ["asset_generation_workflow", "map_pipeline", "narrative_pipeline"],
                "acceptance": ["repeatable content pipeline", "artifact export automated"],
            },
            {
                "name": "M4 Polish and Release Candidate",
                "tasks": ["performance_pass", "bugfix_pass", "release_candidate"],
                "acceptance": ["performance budget met", "release candidate produced"],
            },
        ]

    return [
        {
            "name": "M1 Foundation",
            "tasks": ["scaffold_project", "implement_core", "first_demo"],
            "acceptance": ["first demo works", "known issues documented"],
        },
        {
            "name": "M2 Stabilization",
            "tasks": ["add_tests", "ci_gates", "bugfixes"],
            "acceptance": ["ci gates green", "demo refreshed"],
        },
        {
            "name": "M3 Expansion",
            "tasks": ["extend_features", "content_pack", "qa_regression"],
            "acceptance": ["feature goals met", "qa checklist complete"],
        },
    ]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/plans", response_model=PlanResponse)
def create_plan(req: CreatePlanRequest) -> PlanResponse:
    engine = choose_engine(req.spec)
    milestones = build_milestones(req.spec)
    risks = [
        "scope creep on large requests",
        "asset quality inconsistency",
        "model cost spikes for cloud reasoning",
    ]
    return PlanResponse(
        plan_id=f"plan-{req.spec_id}",
        engine_choice=engine,
        milestones=milestones,
        risks=risks,
    )
