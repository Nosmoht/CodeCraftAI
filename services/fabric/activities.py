from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx
from temporalio import activity

from .core import build_artifact_report, create_project_files, now_iso, project_dir, run_tests
from .git_ops import clone_repo, create_branch, create_pull_request, create_repo, push_repo
from .store import get_project, get_run, save_project, save_run

OPA_URL = os.getenv("OPA_URL", "http://opa:8181")
OPENHANDS_URL = os.getenv("OPENHANDS_URL", "http://openhands:3000")
FABRIC_OUTPUT_DIR = Path(os.getenv("FABRIC_OUTPUT_DIR", "/workspace/autonomous_projects"))
FABRIC_DB_PATH = Path(os.getenv("FABRIC_DB_PATH", "/workspace/autonomous_projects/fabric.db"))


@activity.defn
async def evaluate_policy(step: dict[str, Any]) -> dict[str, Any]:
    payload = {
        "input": {
            "action_type": step["action_type"],
            "estimated_cost_usd": step["estimated_cost_usd"],
            "destructive": False,
            "public_deploy": step["action_type"] == "public_deploy",
            "license_risk": False,
        }
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(f"{OPA_URL}/v1/data/fabric/allow", json=payload)
        response.raise_for_status()
        result = response.json().get("result", {})
    return {
        "requires_approval": bool(result.get("requires_approval", False)),
        "reasons": result.get("reasons", []),
    }


def _save(run: dict[str, Any]) -> None:
    save_run(FABRIC_DB_PATH, run, now_iso())


@activity.defn
async def set_run_status(run_id: str, status: str, pending_step_index: int | None = None, approval_reason: list[str] | None = None) -> dict[str, Any]:
    run = get_run(FABRIC_DB_PATH, run_id)
    if run is None:
        raise RuntimeError(f"run not found: {run_id}")
    run["status"] = status
    run["pending_step_index"] = pending_step_index
    run["approval_reason"] = approval_reason
    _save(run)
    return run


@activity.defn
async def mark_step(
    run_id: str,
    step_idx: int,
    status: str,
    error: str | None = None,
    step_output: str | None = None,
    step_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    run = get_run(FABRIC_DB_PATH, run_id)
    if run is None:
        raise RuntimeError(f"run not found: {run_id}")
    run["steps"][step_idx]["status"] = status
    if step_output is not None:
        run["steps"][step_idx]["output"] = step_output
    if step_metadata:
        runtime = run.get("runtime") or {}
        runtime.update(step_metadata)
        run["runtime"] = runtime
    if error:
        run["error"] = error
    _save(run)
    return run


@activity.defn
async def execute_step(run_id: str, step_idx: int) -> dict[str, Any]:
    run = get_run(FABRIC_DB_PATH, run_id)
    if run is None:
        raise RuntimeError(f"run not found: {run_id}")

    step = run["steps"][step_idx]
    project = get_project(FABRIC_DB_PATH, run["project_id"])
    if project is None:
        raise RuntimeError(f"project not found: {run['project_id']}")

    target_dir = project_dir(FABRIC_OUTPUT_DIR, project["project_id"])

    if step["action_type"] == "repo_create":
        repo_result = await create_repo(project.get("spec", {}))
        project["spec"]["repo_provider"] = repo_result["provider"]
        project["spec"]["repo_remote_url"] = repo_result["remote_url"]
        save_project(FABRIC_DB_PATH, project, now_iso())
        return {"ok": True, "output": f"created {repo_result['remote_url']}"}

    if step["action_type"] == "repo_clone":
        if step.get("repo_clone_url") and not project["spec"].get("repo_clone_url"):
            project["spec"]["repo_clone_url"] = step["repo_clone_url"]
            save_project(FABRIC_DB_PATH, project, now_iso())
        clone_result = clone_repo(project.get("spec", {}), target_dir)
        return {"ok": True, "output": clone_result.get("status", "cloned")}

    if step["action_type"] == "repo_branch_create":
        if step.get("branch_name"):
            project["spec"]["repo_branch"] = step["branch_name"]
        if step.get("base_branch"):
            project["spec"]["repo_base_branch"] = step["base_branch"]
        save_project(FABRIC_DB_PATH, project, now_iso())
        branch_result = create_branch(project.get("spec", {}), target_dir)
        return {
            "ok": True,
            "output": f"branch {branch_result.get('branch')}",
            "metadata": {"repo_branch": branch_result.get("branch")},
        }

    if step["action_type"] in {"repo_write", "implement_code"}:
        create_project_files(FABRIC_OUTPUT_DIR, project)
        return {"ok": True, "output": ""}

    if step["action_type"] == "ci_run":
        ok, output = run_tests(target_dir)
        return {"ok": ok, "output": output}

    if step["action_type"] == "artifact_publish":
        return {"ok": True, "output": ""}

    if step["action_type"] == "repo_push":
        push_result = push_repo(project.get("spec", {}), target_dir)
        metadata: dict[str, Any] = {
            "repo_remote_url": push_result.get("remote_url"),
            "repo_branch": push_result.get("branch"),
            "repo_base_branch": push_result.get("base_branch"),
            "commit_sha": push_result.get("commit_sha"),
        }
        commit_sha = push_result.get("commit_sha")
        if commit_sha:
            metadata["commit_sha_list"] = [commit_sha]
        return {"ok": True, "output": push_result.get("status", "pushed"), "metadata": metadata}

    if step["action_type"] == "repo_pr_create":
        pr_result = await create_pull_request(project.get("spec", {}))
        return {
            "ok": True,
            "output": pr_result.get("status", "opened"),
            "metadata": {
                "pr_url": pr_result.get("pr_url"),
                "pr_number": pr_result.get("pr_number"),
                "repo_branch": pr_result.get("branch"),
                "repo_base_branch": pr_result.get("base_branch"),
            },
        }

    return {"ok": True, "output": ""}


@activity.defn
async def complete_run(run_id: str, last_test_output: str) -> dict[str, Any]:
    run = get_run(FABRIC_DB_PATH, run_id)
    if run is None:
        raise RuntimeError(f"run not found: {run_id}")
    project = get_project(FABRIC_DB_PATH, run["project_id"])
    if project is None:
        raise RuntimeError(f"project not found: {run['project_id']}")

    run["status"] = "completed"
    run["artifact_report"] = build_artifact_report(FABRIC_OUTPUT_DIR, run, project, last_test_output)
    _save(run)
    return run
