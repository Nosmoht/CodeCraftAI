from __future__ import annotations

import os
import asyncio
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from temporalio.client import Client, WorkflowFailureError
from temporalio.common import WorkflowIDReusePolicy

from .core import build_steps, now_iso
from .model_router import choose_model_plan, required_local_models
from .store import get_project, get_run, init_db, save_project, save_run
from .workflows import FabricRunWorkflow

app = FastAPI(title="fabric-api", version="0.3.0")

CLARIFIER_URL = os.getenv("CLARIFIER_URL", "http://clarifier:8101")
PLANNER_URL = os.getenv("PLANNER_URL", "http://planner:8102")
CLOUD_DAILY_BUDGET_USD = float(os.getenv("CLOUD_DAILY_BUDGET_USD", "20"))
FABRIC_DB_PATH = Path(os.getenv("FABRIC_DB_PATH", "/workspace/autonomous_projects/fabric.db"))
TEMPORAL_ADDRESS = os.getenv("TEMPORAL_ADDRESS", "temporal:7233")
TEMPORAL_NAMESPACE = os.getenv("TEMPORAL_NAMESPACE", "default")
TEMPORAL_TASK_QUEUE = os.getenv("TEMPORAL_TASK_QUEUE", "fabric-task-queue")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434")
OLLAMA_AUTO_PULL = os.getenv("OLLAMA_AUTO_PULL", "true").strip().lower() in {"1", "true", "yes", "on"}
OLLAMA_PULL_TIMEOUT_SECONDS = int(os.getenv("OLLAMA_PULL_TIMEOUT_SECONDS", "1800"))
LOCAL_CHAT_MODEL = os.getenv("LOCAL_CHAT_MODEL", "qwen2.5:7b-instruct-q4_K_M")
LOCAL_REASONING_MODEL = os.getenv("LOCAL_REASONING_MODEL", "qwen2.5:7b-instruct-q4_K_M")
LOCAL_EMBED_MODEL = os.getenv("LOCAL_EMBED_MODEL", "nomic-embed-text")
CLOUD_CHAT_MODEL = os.getenv("CLOUD_CHAT_MODEL", "gpt-4.1-mini")


class CreateProjectRequest(BaseModel):
    request_text: str = Field(min_length=3)


class ClarifyProjectRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


class StartRunRequest(BaseModel):
    use_cloud_reasoning: bool = True


class ApproveRunRequest(BaseModel):
    note: str | None = None


async def temporal_client() -> Client:
    attempts = 20
    last_err: Exception | None = None
    for _ in range(attempts):
        try:
            return await Client.connect(TEMPORAL_ADDRESS, namespace=TEMPORAL_NAMESPACE)
        except Exception as exc:
            last_err = exc
            await asyncio.sleep(1)
    raise HTTPException(status_code=503, detail=f"Temporal unavailable: {last_err}")


@app.on_event("startup")
def on_startup() -> None:
    init_db(FABRIC_DB_PATH)


async def post_json(base_url: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
    url = f"{base_url}{path}"
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        return response.json()


async def ollama_installed_models() -> set[str]:
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.get(f"{OLLAMA_URL}/api/tags")
        response.raise_for_status()
        payload = response.json()
    names = set()
    for item in payload.get("models", []):
        name = item.get("name")
        if name:
            names.add(str(name))
    return names


async def ollama_pull_model(model: str) -> None:
    timeout = httpx.Timeout(OLLAMA_PULL_TIMEOUT_SECONDS, connect=20.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", f"{OLLAMA_URL}/api/pull", json={"name": model}) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                # consume the stream until completion
                if '"status":"success"' in line:
                    return


async def ensure_local_models(models: list[str]) -> list[str]:
    try:
        installed = await ollama_installed_models()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Ollama unavailable for model selection: {exc}") from exc

    missing = [m for m in models if m not in installed]
    if not missing:
        return []
    if not OLLAMA_AUTO_PULL:
        raise HTTPException(
            status_code=409,
            detail=f"Missing local models: {', '.join(missing)} (set OLLAMA_AUTO_PULL=true or pre-pull models)",
        )

    for model in missing:
        await ollama_pull_model(model)

    return missing


async def ensure_plan(project: dict[str, Any]) -> dict[str, Any]:
    plan = await post_json(PLANNER_URL, "/v1/plans", {"spec_id": project["spec_id"], "spec": project["spec"]})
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

    response = await post_json(CLARIFIER_URL, f"/v1/specs/{project['spec_id']}/answers", {"answers": req.answers})
    project["spec"] = response["spec"]
    project["questions"] = response["questions"]

    if response["status"] == "ready_for_plan":
        project = await ensure_plan(project)
    else:
        project["status"] = "clarification_pending"
        save_project(FABRIC_DB_PATH, project, now_iso())

    return project


@app.post("/v1/projects/{project_id}/run")
async def start_run(project_id: str, req: StartRunRequest) -> dict[str, Any]:
    project = get_project(FABRIC_DB_PATH, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")
    if project.get("status") != "ready_to_run":
        raise HTTPException(status_code=409, detail="project is not ready to run")

    run_id = str(uuid4())
    model_plan = choose_model_plan(
        project.get("spec", {}),
        req.use_cloud_reasoning,
        CLOUD_DAILY_BUDGET_USD,
        LOCAL_CHAT_MODEL,
        LOCAL_REASONING_MODEL,
        LOCAL_EMBED_MODEL,
        CLOUD_CHAT_MODEL,
    )
    model_route = model_plan["route"]
    steps = build_steps(project, model_route, model_plan)
    pulled_models = await ensure_local_models(required_local_models(model_plan))

    run = {
        "run_id": run_id,
        "project_id": project_id,
        "status": "queued",
        "steps": steps,
        "model_plan": model_plan,
        "pulled_models": pulled_models,
        "pending_step_index": None,
        "approval_reason": None,
        "artifact_report": None,
        "runtime": {},
        "error": None,
        "approved_step_indexes": [],
        "created_at": now_iso(),
    }
    save_run(FABRIC_DB_PATH, run, now_iso())

    client = await temporal_client()
    await client.start_workflow(
        FabricRunWorkflow.run,
        run_id,
        id=f"fabric-run-{run_id}",
        task_queue=TEMPORAL_TASK_QUEUE,
        id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
    )
    return run


@app.get("/v1/runs/{run_id}")
async def get_run_endpoint(run_id: str) -> dict[str, Any]:
    run = get_run(FABRIC_DB_PATH, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")

    client = await temporal_client()
    handle = client.get_workflow_handle(f"fabric-run-{run_id}")
    try:
        state = await handle.query(FabricRunWorkflow.get_state)
        if state and run.get("status") != state.get("status") and state.get("status") in {
            "running",
            "awaiting_approval",
            "completed",
            "failed",
        }:
            run["status"] = state["status"]
            run["pending_step_index"] = state.get("pending_step_index")
            run["approval_reason"] = state.get("approval_reason")
            run["approved_step_indexes"] = state.get("approved_step_indexes") or run.get("approved_step_indexes")
            run["error"] = state.get("error")
            save_run(FABRIC_DB_PATH, run, now_iso())
    except Exception:
        pass

    return run


@app.post("/v1/runs/{run_id}/approve")
async def approve_run(run_id: str, req: ApproveRunRequest) -> dict[str, Any]:
    run = get_run(FABRIC_DB_PATH, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run.get("status") != "awaiting_approval":
        raise HTTPException(status_code=409, detail="run is not awaiting approval")

    idx = run.get("pending_step_index")
    if idx is None:
        raise HTTPException(status_code=409, detail="no pending step found")

    client = await temporal_client()
    handle = client.get_workflow_handle(f"fabric-run-{run_id}")
    await handle.signal(FabricRunWorkflow.approve_step, int(idx))

    approved = set(run.get("approved_step_indexes") or [])
    approved.add(int(idx))
    run["approved_step_indexes"] = sorted(approved)
    run["approval_note"] = req.note
    run["status"] = "running"
    run["pending_step_index"] = None
    run["approval_reason"] = None
    save_run(FABRIC_DB_PATH, run, now_iso())
    return run


@app.get("/v1/runs/{run_id}/artifacts")
def get_artifacts(run_id: str) -> dict[str, Any]:
    run = get_run(FABRIC_DB_PATH, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run.get("status") != "completed":
        raise HTTPException(status_code=409, detail="artifacts available after completion")
    return run["artifact_report"]
