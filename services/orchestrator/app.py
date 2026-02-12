from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from core import build_steps, determine_model_route, now_iso
from run_queue import RunQueue
from store import get_project, get_run, init_db, save_project, save_run

app = FastAPI(title="fabric-orchestrator", version="0.2.0")

CLARIFIER_URL = os.getenv("CLARIFIER_URL", "http://clarifier:8101")
PLANNER_URL = os.getenv("PLANNER_URL", "http://planner:8102")
CLOUD_DAILY_BUDGET_USD = float(os.getenv("CLOUD_DAILY_BUDGET_USD", "20"))
FABRIC_OUTPUT_DIR = Path(os.getenv("FABRIC_OUTPUT_DIR", "/workspace/autonomous_projects"))
FABRIC_DB_PATH = Path(os.getenv("FABRIC_DB_PATH", "/workspace/autonomous_projects/fabric.db"))
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
FABRIC_RUN_QUEUE = os.getenv("FABRIC_RUN_QUEUE", "fabric:run_queue")

run_queue = RunQueue(REDIS_URL, FABRIC_RUN_QUEUE)


class CreateProjectRequest(BaseModel):
    request_text: str = Field(min_length=3)


class ClarifyProjectRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


class StartRunRequest(BaseModel):
    use_cloud_reasoning: bool = True


class ApproveRunRequest(BaseModel):
    note: str | None = None


@app.on_event("startup")
def on_startup() -> None:
    FABRIC_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    init_db(FABRIC_DB_PATH)


async def post_json(base_url: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
    url = f"{base_url}{path}"
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        return response.json()


async def ensure_plan(project: dict[str, Any]) -> dict[str, Any]:
    spec_id = project.get("spec_id")
    spec = project.get("spec")
    if not spec_id or not spec:
        raise HTTPException(status_code=409, detail="project missing spec")

    plan = await post_json(PLANNER_URL, "/v1/plans", {"spec_id": spec_id, "spec": spec})
    project["plan"] = plan
    project["status"] = "ready_to_run"
    save_project(FABRIC_DB_PATH, project, now_iso())
    return project


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/projects")
async def create_project(req: CreateProjectRequest) -> dict[str, Any]:
    project_id = str(uuid4())
    clarify = await post_json(CLARIFIER_URL, "/v1/specs", {"request_text": req.request_text})

    project = {
        "project_id": project_id,
        "status": "clarification_pending" if clarify["status"] == "needs_clarification" else "planning",
        "spec_id": clarify["spec_id"],
        "spec": clarify["spec"],
        "questions": clarify["questions"],
        "plan": None,
        "created_at": now_iso(),
    }
    save_project(FABRIC_DB_PATH, project, now_iso())

    if clarify["status"] == "ready_for_plan":
        project = await ensure_plan(project)

    return project


@app.get("/v1/projects/{project_id}")
def get_project_endpoint(project_id: str) -> dict[str, Any]:
    project = get_project(FABRIC_DB_PATH, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")
    return project


@app.post("/v1/projects/{project_id}/clarify")
async def clarify_project(project_id: str, req: ClarifyProjectRequest) -> dict[str, Any]:
    project = get_project(FABRIC_DB_PATH, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")

    response = await post_json(
        CLARIFIER_URL,
        f"/v1/specs/{project['spec_id']}/answers",
        {"answers": req.answers},
    )

    project["spec"] = response["spec"]
    project["questions"] = response["questions"]

    if response["status"] == "ready_for_plan":
        project = await ensure_plan(project)
    else:
        project["status"] = "clarification_pending"
        save_project(FABRIC_DB_PATH, project, now_iso())

    return project


@app.post("/v1/projects/{project_id}/run")
def start_run(project_id: str, req: StartRunRequest) -> dict[str, Any]:
    project = get_project(FABRIC_DB_PATH, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")
    if project.get("status") != "ready_to_run":
        raise HTTPException(status_code=409, detail="project is not ready to run")

    run_id = str(uuid4())
    model_route = determine_model_route(project, req.use_cloud_reasoning, CLOUD_DAILY_BUDGET_USD)
    steps = build_steps(project, model_route)

    run = {
        "run_id": run_id,
        "project_id": project_id,
        "status": "queued",
        "steps": steps,
        "pending_step_index": None,
        "approval_reason": None,
        "artifact_report": None,
        "error": None,
        "approved_step_indexes": [],
        "created_at": now_iso(),
    }
    save_run(FABRIC_DB_PATH, run, now_iso())
    run_queue.enqueue(run_id)
    return run


@app.get("/v1/runs/{run_id}")
def get_run_endpoint(run_id: str) -> dict[str, Any]:
    run = get_run(FABRIC_DB_PATH, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


@app.post("/v1/runs/{run_id}/approve")
def approve_run(run_id: str, req: ApproveRunRequest) -> dict[str, Any]:
    run = get_run(FABRIC_DB_PATH, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run.get("status") != "awaiting_approval":
        raise HTTPException(status_code=409, detail="run is not awaiting approval")

    idx = run.get("pending_step_index")
    if idx is None:
        raise HTTPException(status_code=409, detail="no pending step found")

    approved = set(run.get("approved_step_indexes") or [])
    approved.add(int(idx))
    run["approved_step_indexes"] = sorted(approved)
    run["approval_note"] = req.note
    run["status"] = "queued"
    run["pending_step_index"] = None
    run["approval_reason"] = None
    save_run(FABRIC_DB_PATH, run, now_iso())
    run_queue.enqueue(run_id)
    return run


@app.get("/v1/runs/{run_id}/artifacts")
def get_artifacts(run_id: str) -> dict[str, Any]:
    run = get_run(FABRIC_DB_PATH, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run.get("status") != "completed":
        raise HTTPException(status_code=409, detail="artifacts available after completion")
    return run["artifact_report"]
