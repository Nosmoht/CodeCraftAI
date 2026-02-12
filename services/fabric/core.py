from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from textwrap import dedent
from typing import Any

from .model_router import step_model


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def project_dir(base_dir: Path, project_id: str) -> Path:
    return base_dir / project_id


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def determine_model_route(project: dict[str, Any], use_cloud_reasoning: bool, cloud_daily_budget_usd: float) -> str:
    spec = project.get("spec", {})
    complexity = spec.get("complexity", "medium")
    if use_cloud_reasoning and complexity in {"large", "medium"} and cloud_daily_budget_usd > 0:
        return "cloud"
    return "local"


def build_steps(project: dict[str, Any], model_route: str, model_plan: dict[str, str] | None = None) -> list[dict[str, Any]]:
    plan = project.get("plan", {})
    spec = project.get("spec", {})
    milestones = plan.get("milestones", [])
    steps: list[dict[str, Any]] = []

    repo_provider = spec.get("repo_provider")
    repo_name = spec.get("repo_name")
    repo_visibility = spec.get("repo_visibility", "private")
    repo_clone_url = spec.get("repo_clone_url")
    repo_context = bool(repo_clone_url or (spec.get("repo_create_requested") and repo_provider and repo_name))
    repo_pr_requested = bool(spec.get("repo_pr_requested"))
    repo_base_branch = str(spec.get("repo_base_branch") or "main")
    repo_branch = str(spec.get("repo_branch") or f"fabric/{project['project_id'][:8]}")

    if spec.get("repo_create_requested") and repo_provider and repo_name:
        selected_model = step_model("repo_create", model_plan) if model_plan else model_route
        steps.append(
            {
                "task": "create_repository",
                "action_type": "repo_create",
                "status": "pending",
                "model_route": model_route,
                "model_name": selected_model,
                "repo_provider": repo_provider,
                "repo_name": repo_name,
                "repo_visibility": repo_visibility,
                "estimated_cost_usd": 0.0,
            }
        )

    if repo_clone_url:
        selected_model = step_model("repo_clone", model_plan) if model_plan else model_route
        steps.append(
            {
                "task": "clone_repository",
                "action_type": "repo_clone",
                "status": "pending",
                "model_route": model_route,
                "model_name": selected_model,
                "repo_clone_url": repo_clone_url,
                "estimated_cost_usd": 0.0,
            }
        )

    if repo_context:
        selected_model = step_model("repo_branch_create", model_plan) if model_plan else model_route
        steps.append(
            {
                "task": "create_or_switch_branch",
                "action_type": "repo_branch_create",
                "status": "pending",
                "model_route": model_route,
                "model_name": selected_model,
                "branch_name": repo_branch,
                "base_branch": repo_base_branch,
                "estimated_cost_usd": 0.0,
            }
        )

    if not milestones:
        return steps

    first = milestones[0]
    raw_tasks = first.get("tasks", [])
    for task in raw_tasks:
        action_type = "implement_code"
        if "test" in task or "ci" in task:
            action_type = "ci_run"
        elif "release" in task:
            action_type = "artifact_publish"
        elif "scaffold" in task:
            action_type = "repo_write"

        selected_model = step_model(action_type, model_plan) if model_plan else model_route
        steps.append(
            {
                "task": task,
                "action_type": action_type,
                "status": "pending",
                "model_route": model_route,
                "model_name": selected_model,
                "estimated_cost_usd": 2.0 if model_route == "cloud" else 0.0,
            }
        )

    has_ci = any(s["action_type"] == "ci_run" for s in steps)
    has_publish = any(s["action_type"] == "artifact_publish" for s in steps)
    if not has_ci:
        selected_model = step_model("ci_run", model_plan) if model_plan else model_route
        steps.append(
            {
                "task": "run_quality_gates",
                "action_type": "ci_run",
                "status": "pending",
                "model_route": model_route,
                "model_name": selected_model,
                "estimated_cost_usd": 0.0,
            }
        )
    if not has_publish:
        selected_model = step_model("artifact_publish", model_plan) if model_plan else model_route
        steps.append(
            {
                "task": "publish_artifacts",
                "action_type": "artifact_publish",
                "status": "pending",
                "model_route": model_route,
                "model_name": selected_model,
                "estimated_cost_usd": 0.0,
            }
        )

    if repo_context:
        selected_model = step_model("repo_push", model_plan) if model_plan else model_route
        steps.append(
            {
                "task": "commit_and_push_repository",
                "action_type": "repo_push",
                "status": "pending",
                "model_route": model_route,
                "model_name": selected_model,
                "estimated_cost_usd": 0.0,
            }
        )

    if repo_clone_url and repo_pr_requested:
        selected_model = step_model("repo_pr_create", model_plan) if model_plan else model_route
        steps.append(
            {
                "task": "create_pull_request",
                "action_type": "repo_pr_create",
                "status": "pending",
                "model_route": model_route,
                "model_name": selected_model,
                "base_branch": repo_base_branch,
                "estimated_cost_usd": 0.0,
            }
        )
    return steps


def render_calculator_project(target_dir: Path) -> None:
    write_text(
        target_dir / "calculator.py",
        dedent(
            """
            def add(a: float, b: float) -> float:
                return a + b

            def sub(a: float, b: float) -> float:
                return a - b

            def mul(a: float, b: float) -> float:
                return a * b

            def div(a: float, b: float) -> float:
                if b == 0:
                    raise ZeroDivisionError("division by zero")
                return a / b
            """
        ).strip()
        + "\n",
    )
    write_text(
        target_dir / "tests" / "test_calculator.py",
        dedent(
            """
            import pytest
            from calculator import add, div, mul, sub

            def test_add():
                assert add(2, 3) == 5

            def test_sub():
                assert sub(7, 4) == 3

            def test_mul():
                assert mul(6, 7) == 42

            def test_div():
                assert div(8, 2) == 4

            def test_div_zero():
                with pytest.raises(ZeroDivisionError):
                    div(1, 0)
            """
        ).strip()
        + "\n",
    )


def render_generic_software_project(target_dir: Path, request_text: str) -> None:
    write_text(
        target_dir / "main.py",
        dedent(
            f"""
            \"\"\"Autogenerated MVP based on: {request_text}\"\"\"

            def main() -> None:
                print("Project scaffold created successfully.")

            if __name__ == "__main__":
                main()
            """
        ).strip()
        + "\n",
    )
    write_text(
        target_dir / "tests" / "test_smoke.py",
        dedent(
            """
            from main import main

            def test_main_runs():
                main()
            """
        ).strip()
        + "\n",
    )


def render_game_prototype(target_dir: Path, spec: dict[str, Any], plan: dict[str, Any]) -> None:
    style = spec.get("visual_style") or "undecided"
    loop = spec.get("core_loop") or "iterate core mechanics"
    write_text(
        target_dir / "GAME_DESIGN.md",
        dedent(
            f"""
            # Game Design Snapshot

            - Request: {spec.get("request_text")}
            - Style: {style}
            - Core Loop: {loop}
            - Complexity: {spec.get("complexity")}
            - Engine Suggestion: {plan.get("engine_choice")}

            ## Vertical Slice Goal
            Deliver one playable loop with placeholder assets and measurable feedback criteria.
            """
        ).strip()
        + "\n",
    )
    write_text(
        target_dir / "prototype.py",
        dedent(
            """
            def run():
                print("Vertical slice prototype placeholder")
                print("Loop: Explore -> Collect -> Upgrade -> Repeat")

            if __name__ == "__main__":
                run()
            """
        ).strip()
        + "\n",
    )
    write_text(
        target_dir / "tests" / "test_prototype.py",
        dedent(
            """
            from prototype import run

            def test_prototype_runs():
                run()
            """
        ).strip()
        + "\n",
    )


def create_project_files(base_dir: Path, project: dict[str, Any]) -> Path:
    project_id = project["project_id"]
    spec = project["spec"]
    plan = project.get("plan") or {}
    target_dir = project_dir(base_dir, project_id)
    target_dir.mkdir(parents=True, exist_ok=True)

    write_json(target_dir / "spec.json", spec)
    write_json(target_dir / "plan.json", plan)

    request_text = str(spec.get("request_text", "")).lower()
    project_type = spec.get("project_type")
    if "taschenrechner" in request_text or "calculator" in request_text:
        render_calculator_project(target_dir)
    elif project_type == "game":
        render_game_prototype(target_dir, spec, plan)
    else:
        render_generic_software_project(target_dir, spec.get("request_text", "generic software project"))

    write_text(
        target_dir / "README.md",
        dedent(
            f"""
            # Autonomous Project Output

            - Project ID: {project_id}
            - Generated At: {now_iso()}
            - Request: {spec.get("request_text")}

            ## Run tests
            ```bash
            python -m pytest -q
            ```
            """
        ).strip()
        + "\n",
    )
    return target_dir


def run_tests(target_dir: Path) -> tuple[bool, str]:
    try:
        result = subprocess.run(
            ["python", "-m", "pytest", "-q"],
            cwd=target_dir,
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        return False, "pytest timeout after 120s"

    output = (result.stdout or "") + (result.stderr or "")
    return result.returncode == 0, output.strip()


def build_artifact_report(base_dir: Path, run: dict[str, Any], project: dict[str, Any], last_test_output: str) -> dict[str, Any]:
    pdir = project_dir(base_dir, project["project_id"])
    rel_dir = f"autonomous_projects/{project['project_id']}"
    runtime = run.get("runtime") or {}
    commit_sha = runtime.get("commit_sha")
    commit_sha_list = runtime.get("commit_sha_list") or ([commit_sha] if commit_sha else [])
    return {
        "summary": "Run completed successfully",
        "project_id": project["project_id"],
        "output_dir": str(pdir),
        "output_dir_relative": rel_dir,
        "completed_steps": [s["task"] for s in run["steps"] if s["status"] == "completed"],
        "demo_instructions": f"Run `cd {rel_dir} && python -m pytest -q` on the host.",
        "last_test_output": last_test_output,
        "repo_remote_url": runtime.get("repo_remote_url") or project.get("spec", {}).get("repo_remote_url"),
        "branch_name": runtime.get("repo_branch"),
        "commit_sha": commit_sha,
        "commit_sha_list": commit_sha_list,
        "pr_url": runtime.get("pr_url"),
        "pr_number": runtime.get("pr_number"),
        "remaining_risks": ["manual user feedback still required"],
    }
