from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import httpx

from core import build_artifact_report, create_project_files, now_iso, project_dir, run_tests
from run_queue import RunQueue
from store import get_project, get_run, init_db, save_run

POLICY_URL = os.getenv("POLICY_URL", "http://policy:8103")
FABRIC_OUTPUT_DIR = Path(os.getenv("FABRIC_OUTPUT_DIR", "/workspace/autonomous_projects"))
FABRIC_DB_PATH = Path(os.getenv("FABRIC_DB_PATH", "/workspace/autonomous_projects/fabric.db"))
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
FABRIC_RUN_QUEUE = os.getenv("FABRIC_RUN_QUEUE", "fabric:run_queue")

run_queue = RunQueue(REDIS_URL, FABRIC_RUN_QUEUE)


def set_run_state(run: dict[str, Any], status: str) -> None:
    run["status"] = status
    save_run(FABRIC_DB_PATH, run, now_iso())


def execute_step(run: dict[str, Any], project: dict[str, Any], step: dict[str, Any]) -> tuple[bool, str]:
    target_dir = project_dir(FABRIC_OUTPUT_DIR, project["project_id"])

    if step["action_type"] in {"repo_write", "implement_code"}:
        create_project_files(FABRIC_OUTPUT_DIR, project)
        return True, ""
    if step["action_type"] == "ci_run":
        return run_tests(target_dir)
    if step["action_type"] == "artifact_publish":
        return True, ""
    return True, ""


async def evaluate_policy(step: dict[str, Any]) -> dict[str, Any]:
    payload = {
        "action_type": step["action_type"],
        "estimated_cost_usd": step["estimated_cost_usd"],
        "destructive": False,
        "public_deploy": step["action_type"] == "public_deploy",
        "license_risk": False,
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(f"{POLICY_URL}/v1/policy/evaluate", json=payload)
        response.raise_for_status()
        return response.json()


async def process_run(run_id: str) -> None:
    run = get_run(FABRIC_DB_PATH, run_id)
    if run is None:
        return
    if run.get("status") not in {"queued", "running"}:
        return

    project = get_project(FABRIC_DB_PATH, run["project_id"])
    if project is None:
        run["status"] = "failed"
        run["error"] = "project not found"
        save_run(FABRIC_DB_PATH, run, now_iso())
        return

    run["status"] = "running"
    save_run(FABRIC_DB_PATH, run, now_iso())

    last_test_output = ""
    approved_indexes = set(run.get("approved_step_indexes") or [])

    for idx, step in enumerate(run["steps"]):
        if step["status"] == "completed":
            continue

        try:
            policy = await evaluate_policy(step)
        except Exception as exc:
            run["status"] = "failed"
            run["error"] = f"policy evaluation failed: {exc}"
            step["status"] = "failed"
            save_run(FABRIC_DB_PATH, run, now_iso())
            return

        if policy.get("requires_approval") and idx not in approved_indexes:
            run["status"] = "awaiting_approval"
            run["pending_step_index"] = idx
            run["approval_reason"] = policy.get("reasons") or []
            save_run(FABRIC_DB_PATH, run, now_iso())
            return

        ok, output = execute_step(run, project, step)
        if step["action_type"] == "ci_run":
            last_test_output = output
        if not ok:
            step["status"] = "failed"
            run["status"] = "failed"
            run["error"] = output
            save_run(FABRIC_DB_PATH, run, now_iso())
            return

        step["status"] = "completed"
        save_run(FABRIC_DB_PATH, run, now_iso())

    run["status"] = "completed"
    run["artifact_report"] = build_artifact_report(FABRIC_OUTPUT_DIR, run, project, last_test_output)
    save_run(FABRIC_DB_PATH, run, now_iso())


async def main() -> None:
    FABRIC_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    init_db(FABRIC_DB_PATH)

    while True:
        run_id = run_queue.dequeue(timeout_seconds=5)
        if not run_id:
            time.sleep(0.2)
            continue
        await process_run(run_id)


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
