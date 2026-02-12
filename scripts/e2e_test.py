#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

DEFAULT_TASK_PROMPT = """You are an autonomous software engineering agent operating on a Git repository.

## Mission
Validate and, if needed, implement the project vision in this repository:
https://github.com/Nosmoht/CodeCraftAI

## Mandatory workflow
1. Clone the repository.
2. Read and analyze:
   - README.md
   - docs/01-vision.md
3. Decide whether the current implementation fulfills the vision.
4. If the vision is not fully implemented:
   - create and apply the necessary code and documentation changes,
   - run relevant tests/checks,
   - ensure docs are accurate and complete.
5. In all cases, verify documentation correctness and completeness, and fix issues if found.
6. Create a new branch for your work.
7. Commit changes with clear conventional commit messages.
8. Push the branch to origin.
9. Open a Pull Request against `main`.

## Constraints
- Make minimal, focused, production-safe changes.
- Preserve existing architecture unless change is required to satisfy the vision.
- Do not leak secrets or modify unrelated files.
- If requirements are ambiguous, ask concise clarification questions before major changes.
- If no code change is needed, still create a branch and PR containing a verification report.

## Expected outputs
- A short verification summary:
  - vision compliance status,
  - gaps found,
  - what was changed and why.
- Branch name.
- Commit SHA(s).
- Pull Request URL.
- Test/check results.
"""


class E2EError(RuntimeError):
    pass


def now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def parse_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
            value = value[1:-1]
        values[key.strip()] = value
    return values


def env_or_dotenv(name: str, dotenv: dict[str, str], default: str = "") -> str:
    return os.getenv(name, "").strip() or dotenv.get(name, "").strip() or default


def log(msg: str) -> None:
    print(msg, flush=True)


def run_cmd(
    cmd: list[str],
    timeout: int | None = None,
    check: bool = True,
    capture_output: bool = True,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(cmd, text=True, capture_output=capture_output, timeout=timeout, check=False)
    if check and result.returncode != 0:
        output = ((result.stdout or "") + "\n" + (result.stderr or "")).strip()
        raise E2EError(f"Command failed ({' '.join(cmd)}): {output[:1200]}")
    return result


def http_json(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    timeout: int = 30,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    data = None
    request_headers = {"Accept": "application/json"}
    if headers:
        request_headers.update(headers)
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        request_headers["Content-Type"] = "application/json"

    req = Request(url=url, data=data, method=method.upper(), headers=request_headers)
    try:
        with urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            if not body.strip():
                return {}
            return json.loads(body)
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        detail = body
        try:
            parsed = json.loads(body)
            detail = parsed.get("detail") or body
        except Exception:
            pass
        raise E2EError(f"{method.upper()} {url} -> HTTP {exc.code}: {str(detail)[:800]}") from exc
    except URLError as exc:
        raise E2EError(f"{method.upper()} {url} failed: {exc}") from exc


def parse_key_values(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        result[key] = value.strip()
    return result


def wait_for_health(base_url: str, timeout_seconds: int, poll_seconds: int) -> None:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            payload = http_json("GET", f"{base_url}/health", timeout=10)
            if payload.get("status") == "ok":
                log(f"Fabric health ready at {base_url}/health")
                return
        except Exception:
            pass
        time.sleep(poll_seconds)
    raise E2EError(f"Fabric API did not become healthy within {timeout_seconds}s")


def wait_for_ollama_pull(timeout_seconds: int, poll_seconds: int) -> None:
    deadline = time.time() + timeout_seconds
    last_state = ""
    while time.time() < deadline:
        result = run_cmd(["make", "ollama-pull-state"], check=False)
        output = ((result.stdout or "") + "\n" + (result.stderr or "")).strip()
        info = parse_key_values(output)
        state = info.get("state", "unknown")
        if state != last_state:
            log(f"Ollama pull state: {state}")
            last_state = state

        if state == "all_pulled":
            return
        if state == "error":
            raise E2EError(f"Ollama pull reported error:\n{output}")
        time.sleep(poll_seconds)

    raise E2EError(f"Ollama pull did not complete within {timeout_seconds}s")


def clarification_answers(questions: list[str]) -> dict[str, str]:
    answers: dict[str, str] = {}
    for question in questions:
        q = question.lower()
        if "targetplattform" in q or "zielplattform" in q or "target platform" in q:
            answers["target_platform"] = "Desktop"
        elif "repo_provider" in q or "github" in q or "gitlab" in q:
            answers["repo_provider"] = "github"
        elif "repo_name" in q:
            answers["repo_name"] = "codecraftai-autonomous-update"
        elif "visuellen stil" in q or "visual style" in q:
            answers["visual_style"] = "low-poly"
        elif "gameplay-loop" in q or "core loop" in q:
            answers["core_loop"] = "plan -> implement -> test -> iterate"
    return answers


def open_webui_base_url(args: argparse.Namespace, dotenv: dict[str, str], host: str) -> str:
    url = args.open_webui_url.strip() or env_or_dotenv("OPEN_WEBUI_URL", dotenv, "")
    if not url:
        url = f"http://{host}:8080"
    return url.rstrip("/")


def resolve_open_webui_token(args: argparse.Namespace, dotenv: dict[str, str]) -> str:
    return args.open_webui_token.strip() or env_or_dotenv("OPEN_WEBUI_API_TOKEN", dotenv, "")


def resolve_open_webui_credentials(args: argparse.Namespace, dotenv: dict[str, str]) -> tuple[str, str]:
    email = args.open_webui_email.strip() or env_or_dotenv("OPEN_WEBUI_EMAIL", dotenv, "")
    password = args.open_webui_password.strip() or env_or_dotenv("OPEN_WEBUI_PASSWORD", dotenv, "")
    return email, password


def resolve_open_webui_model(args: argparse.Namespace, dotenv: dict[str, str]) -> str:
    return (
        args.open_webui_model.strip()
        or env_or_dotenv("OPEN_WEBUI_MODEL", dotenv, "")
        or env_or_dotenv("LOCAL_CHAT_MODEL", dotenv, "qwen2.5:7b-instruct-q4_K_M")
    )


def open_webui_signin(base_url: str, email: str, password: str) -> str:
    payload = {"email": email, "password": password}
    response = http_json("POST", f"{base_url}/api/v1/auths/signin", payload, timeout=30)
    token = str(response.get("token") or "").strip()
    if not token:
        raise E2EError("Open-WebUI signin succeeded but no token returned")
    return token


def build_open_webui_messages(prompt: str, summary: dict[str, Any]) -> tuple[str, str]:
    status = summary.get("status")
    run_id = summary.get("run_id")
    project_id = summary.get("project_id")
    artifact = summary.get("artifact_report") or {}
    errors = summary.get("errors") or []

    user_message = prompt.strip() if prompt.strip() else "(no prompt provided)"
    assistant_lines = [
        f"E2E run status: {status}",
        f"Project ID: {project_id or 'n/a'}",
        f"Run ID: {run_id or 'n/a'}",
    ]

    if artifact:
        assistant_lines.extend(
            [
                f"Branch: {artifact.get('branch_name') or 'n/a'}",
                f"Commit SHA: {artifact.get('commit_sha') or 'n/a'}",
                f"PR URL: {artifact.get('pr_url') or 'n/a'}",
            ]
        )

    if errors:
        assistant_lines.append("Errors:")
        for err in errors:
            assistant_lines.append(f"- {err}")

    assistant_lines.append(f"Summary file: artifacts/e2e/run-{summary.get('timestamp')}.json")
    assistant_message = "\n".join(assistant_lines)
    return user_message, assistant_message


def build_open_webui_progress_message(event: str, payload: dict[str, Any]) -> str:
    lines = ["E2E run status: running", f"Phase: {event}"]
    project_id = payload.get("project_id")
    run_id = payload.get("run_id")
    status = payload.get("status")
    pending = payload.get("pending_step_index")
    reasons = payload.get("approval_reason") or []

    if project_id:
        lines.append(f"Project ID: {project_id}")
    if run_id:
        lines.append(f"Run ID: {run_id}")
    if status:
        lines.append(f"Run status: {status}")
    if pending is not None:
        lines.append(f"Pending step: {pending}")
    if reasons:
        lines.append("Approval reason(s):")
        for reason in reasons:
            lines.append(f"- {reason}")
    return "\n".join(lines)


def create_open_webui_chat(
    base_url: str,
    token: str,
    title: str,
    user_message: str,
    assistant_message: str,
    model_name: str,
) -> dict[str, Any]:
    ts_ms = int(time.time() * 1000)
    ts = int(time.time())
    user_id = str(uuid4())
    assistant_id = str(uuid4())
    models = [model_name] if model_name else []
    user_node = {
        "id": user_id,
        "role": "user",
        "content": user_message,
        "parentId": None,
        "childrenIds": [assistant_id],
        "timestamp": ts,
        "models": models,
    }
    assistant_node = {
        "id": assistant_id,
        "role": "assistant",
        "content": assistant_message,
        "parentId": user_id,
        "childrenIds": [],
        "timestamp": ts,
        "model": model_name,
        "modelName": model_name,
        "modelIdx": 0,
    }
    chat_payload = {
        "id": "",
        "title": title,
        "models": models,
        "params": {},
        "history": {
            "messages": {
                user_id: user_node,
                assistant_id: assistant_node,
            },
            "currentId": assistant_id,
        },
        "messages": [user_node, assistant_node],
        "files": [],
        "tags": [],
        "timestamp": ts_ms,
    }
    headers = {"Authorization": f"Bearer {token}"}
    created = http_json(
        "POST",
        f"{base_url}/api/v1/chats/new",
        {"chat": chat_payload},
        timeout=30,
        headers=headers,
    )
    return {"chat": created, "user_message_id": user_id, "assistant_message_id": assistant_id}


def _webui_public_state(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": state.get("status"),
        "reason": state.get("reason"),
        "error": state.get("error"),
        "chat_id": state.get("chat_id"),
        "chat_url": state.get("chat_url"),
        "title": state.get("title"),
    }


def init_open_webui_mirror(
    enabled: bool,
    base_url: str,
    token: str,
    email: str,
    password: str,
    prompt: str,
    timestamp: str,
    model_name: str,
) -> dict[str, Any]:
    if not enabled:
        return {"status": "disabled"}

    try:
        auth_token = token.strip()
        if not auth_token:
            if not (email and password):
                return {
                    "status": "skipped",
                    "reason": "missing Open-WebUI auth. Set OPEN_WEBUI_API_TOKEN or OPEN_WEBUI_EMAIL/OPEN_WEBUI_PASSWORD.",
                }
            auth_token = open_webui_signin(base_url, email, password)

        user_message = prompt.strip() if prompt.strip() else "(no prompt provided)"
        assistant_message = "E2E run status: running\nPhase: initializing"
        title = f"[E2E] Fabric Run {timestamp} (running)"
        created = create_open_webui_chat(base_url, auth_token, title, user_message, assistant_message, model_name)
        created_chat = created.get("chat") or {}
        chat_id = str(created_chat.get("id") or "").strip()
        if not chat_id:
            return {"status": "failed", "error": "Open-WebUI chat created without id"}

        return {
            "status": "mirrored",
            "base_url": base_url,
            "token": auth_token,
            "chat_id": chat_id,
            "chat_url": f"{base_url}/c/{chat_id}",
            "title": title,
            "model_name": model_name,
            "user_message_id": created.get("user_message_id"),
            "assistant_message_id": created.get("assistant_message_id"),
        }
    except Exception as exc:
        return {"status": "failed", "error": str(exc)}


def update_open_webui_chat_message(state: dict[str, Any], content: str) -> dict[str, Any]:
    if state.get("status") != "mirrored":
        return state
    chat_id = str(state.get("chat_id") or "").strip()
    message_id = str(state.get("assistant_message_id") or "").strip()
    if not chat_id or not message_id:
        return state
    headers = {"Authorization": f"Bearer {state.get('token')}"}
    try:
        chat_response = http_json(
            "GET",
            f"{state.get('base_url')}/api/v1/chats/{chat_id}",
            timeout=30,
            headers=headers,
        )
        chat_payload = chat_response.get("chat") or {}
        history = chat_payload.get("history") or {}
        messages = history.get("messages") or {}
        if message_id not in messages:
            state["status"] = "failed"
            state["error"] = f"assistant message id '{message_id}' not found in chat payload"
            return state

        messages[message_id]["content"] = content
        history["messages"] = messages
        chat_payload["history"] = history

        http_json(
            "POST",
            f"{state.get('base_url')}/api/v1/chats/{chat_id}",
            {"chat": chat_payload},
            timeout=30,
            headers=headers,
        )
        state["last_content"] = content
        return state
    except Exception as exc:
        state["status"] = "failed"
        state["error"] = str(exc)
        return state


def finalize_open_webui_mirror(state: dict[str, Any], prompt: str, summary: dict[str, Any]) -> dict[str, Any]:
    if state.get("status") != "mirrored":
        return state
    _, assistant_message = build_open_webui_messages(prompt, summary)
    return update_open_webui_chat_message(state, assistant_message)


def make_project_ready(base_url: str, project: dict[str, Any]) -> dict[str, Any]:
    loops = 0
    while project.get("status") == "clarification_pending":
        loops += 1
        if loops > 8:
            raise E2EError("Project remained in clarification_pending after 8 attempts")
        questions = project.get("questions") or []
        answers = clarification_answers(questions)
        if not answers:
            raise E2EError(f"Cannot auto-answer clarification questions: {questions}")
        project_id = project["project_id"]
        log(f"Submitting clarification answers ({len(answers)}) for project {project_id}")
        project = http_json("POST", f"{base_url}/v1/projects/{project_id}/clarify", {"answers": answers})
    if project.get("status") != "ready_to_run":
        raise E2EError(f"Project not ready_to_run (status={project.get('status')})")
    return project


def run_fabric_flow(
    base_url: str,
    prompt: str,
    use_cloud_reasoning: bool,
    auto_approve: bool,
    run_timeout_seconds: int,
    poll_seconds: int,
    progress_callback: Any | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    project = http_json("POST", f"{base_url}/v1/projects", {"request_text": prompt})
    if progress_callback:
        progress_callback("project_created", project)
    project = make_project_ready(base_url, project)
    if progress_callback:
        progress_callback("project_ready", project)
    project_id = project["project_id"]
    log(f"Starting run for project {project_id}")
    run = http_json(
        "POST",
        f"{base_url}/v1/projects/{project_id}/run",
        {"use_cloud_reasoning": bool(use_cloud_reasoning)},
    )
    if progress_callback:
        progress_callback("run_started", run)
    run_id = run["run_id"]

    deadline = time.time() + run_timeout_seconds
    last_status: str | None = None
    while time.time() < deadline:
        run = http_json("GET", f"{base_url}/v1/runs/{run_id}")
        status = run.get("status")
        if progress_callback and status != last_status:
            progress_callback("run_status", run)
            last_status = status

        if status == "awaiting_approval":
            idx = run.get("pending_step_index")
            if not auto_approve:
                raise E2EError(f"Run {run_id} requires approval for step {idx}, but auto-approve is disabled")
            log(f"Auto-approving step {idx} for run {run_id}")
            if progress_callback:
                progress_callback("run_auto_approving", run)
            run = http_json("POST", f"{base_url}/v1/runs/{run_id}/approve", {"note": "e2e auto-approval"})
        elif status == "failed":
            raise E2EError(f"Run {run_id} failed: {run.get('error')}")
        elif status == "completed":
            artifacts = http_json("GET", f"{base_url}/v1/runs/{run_id}/artifacts")
            return project, run, artifacts

        time.sleep(poll_seconds)

    raise E2EError(f"Run timed out after {run_timeout_seconds}s")


def validate_result(run: dict[str, Any], artifacts: dict[str, Any], require_pr: bool) -> list[str]:
    errors: list[str] = []
    actions = [str(step.get("action_type") or "") for step in (run.get("steps") or [])]
    for action in ("repo_clone", "repo_push"):
        if action not in actions:
            errors.append(f"Missing required step action: {action}")
    if require_pr:
        if "repo_pr_create" not in actions:
            errors.append("Missing required step action: repo_pr_create")
        if not artifacts.get("pr_url"):
            errors.append("Missing artifact field: pr_url")
    if not artifacts.get("branch_name"):
        errors.append("Missing artifact field: branch_name")
    if not artifacts.get("commit_sha") and not artifacts.get("commit_sha_list"):
        errors.append("Missing artifact field: commit_sha/commit_sha_list")
    return errors


def resolve_prompt(args: argparse.Namespace, dotenv: dict[str, str]) -> str:
    if args.prompt_file:
        return Path(args.prompt_file).read_text(encoding="utf-8").strip()
    if args.task_prompt:
        return args.task_prompt.strip()
    env_prompt = env_or_dotenv("E2E_TASK_PROMPT", dotenv, "")
    if env_prompt:
        return env_prompt
    return DEFAULT_TASK_PROMPT.strip()


def write_summary(path: Path, summary: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="End-to-end test for Autonomous Software Fabric")
    parser.add_argument("--profile", default="gpu-nvidia", choices=["cpu", "gpu-nvidia", "gpu-amd", "none"])
    parser.add_argument("--environment", default="private", choices=["private", "public"])
    parser.add_argument("--startup-timeout-seconds", type=int, default=1800)
    parser.add_argument("--run-timeout-seconds", type=int, default=5400)
    parser.add_argument("--poll-seconds", type=int, default=10)
    parser.add_argument("--task-prompt", default="")
    parser.add_argument("--prompt-file", default="")
    parser.add_argument("--base-url", default="")
    parser.add_argument("--host", default="")
    parser.add_argument("--skip-start", action="store_true")
    parser.add_argument("--skip-ollama-wait", action="store_true")
    parser.add_argument("--auto-approve", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--require-pr", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--use-cloud-reasoning", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--mirror-webui", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--open-webui-url", default="")
    parser.add_argument("--open-webui-email", default="")
    parser.add_argument("--open-webui-password", default="")
    parser.add_argument("--open-webui-token", default="")
    parser.add_argument("--open-webui-model", default="")
    args = parser.parse_args()

    stamp = now_stamp()
    summary_path = Path("artifacts") / "e2e" / f"run-{stamp}.json"
    dotenv = parse_dotenv(Path(".env"))
    host = args.host.strip() or env_or_dotenv("BIND_IP", dotenv, "127.0.0.1")
    base_url = args.base_url.strip() or f"http://{host}:8100"
    prompt = resolve_prompt(args, dotenv)

    summary: dict[str, Any] = {
        "timestamp": stamp,
        "base_url": base_url,
        "profile": args.profile,
        "environment": args.environment,
        "status": "running",
        "project_id": None,
        "run_id": None,
        "artifact_report": None,
        "webui_mirror": {"status": "pending"},
        "errors": [],
    }
    webui_url = open_webui_base_url(args, dotenv, host)
    webui_email, webui_password = resolve_open_webui_credentials(args, dotenv)
    webui_token = resolve_open_webui_token(args, dotenv)
    webui_model = resolve_open_webui_model(args, dotenv)
    mirror_state: dict[str, Any] = {"status": "disabled"}

    try:
        if not args.skip_start:
            log("Starting stack...")
            run_cmd(
                ["python", "start_services.py", "--profile", args.profile, "--environment", args.environment],
                capture_output=False,
            )

        log("Waiting for Fabric API health...")
        wait_for_health(base_url, args.startup_timeout_seconds, args.poll_seconds)

        if not args.skip_ollama_wait:
            log("Waiting for Ollama model pull completion...")
            wait_for_ollama_pull(args.startup_timeout_seconds, args.poll_seconds)

        mirror_state = init_open_webui_mirror(
            enabled=args.mirror_webui,
            base_url=webui_url,
            token=webui_token,
            email=webui_email,
            password=webui_password,
            prompt=prompt,
            timestamp=stamp,
            model_name=webui_model,
        )
        summary["webui_mirror"] = _webui_public_state(mirror_state)
        if mirror_state.get("status") == "mirrored":
            log(f"Open-WebUI mirror active: {mirror_state.get('chat_url')}")
        elif mirror_state.get("status") not in {"disabled"}:
            log(f"Open-WebUI mirror status: {summary['webui_mirror']}")

        def on_progress(event: str, payload: dict[str, Any]) -> None:
            nonlocal mirror_state, summary
            if mirror_state.get("status") != "mirrored":
                return
            progress_message = build_open_webui_progress_message(event, payload or {})
            mirror_state = update_open_webui_chat_message(mirror_state, progress_message)
            summary["webui_mirror"] = _webui_public_state(mirror_state)

        log("Submitting autonomous mission to fabric...")
        project, run, artifacts = run_fabric_flow(
            base_url=base_url,
            prompt=prompt,
            use_cloud_reasoning=args.use_cloud_reasoning,
            auto_approve=args.auto_approve,
            run_timeout_seconds=args.run_timeout_seconds,
            poll_seconds=args.poll_seconds,
            progress_callback=on_progress,
        )
        summary["project_id"] = project.get("project_id")
        summary["run_id"] = run.get("run_id")
        summary["artifact_report"] = artifacts

        validation_errors = validate_result(run, artifacts, args.require_pr)
        if validation_errors:
            summary["status"] = "failed_validation"
            summary["errors"] = validation_errors
            mirror_state = finalize_open_webui_mirror(mirror_state, prompt, summary)
            summary["webui_mirror"] = _webui_public_state(mirror_state)
            write_summary(summary_path, summary)
            for item in validation_errors:
                log(f"VALIDATION ERROR: {item}")
            if summary["webui_mirror"].get("status") == "mirrored":
                log(f"Open-WebUI chat mirrored: {summary['webui_mirror'].get('chat_url')}")
            return 7

        summary["status"] = "success"
        mirror_state = finalize_open_webui_mirror(mirror_state, prompt, summary)
        summary["webui_mirror"] = _webui_public_state(mirror_state)
        write_summary(summary_path, summary)
        log(f"E2E SUCCESS: run_id={run.get('run_id')}")
        log(f"Branch: {artifacts.get('branch_name')}")
        log(f"PR URL: {artifacts.get('pr_url')}")
        if summary["webui_mirror"].get("status") == "mirrored":
            log(f"Open-WebUI chat mirrored: {summary['webui_mirror'].get('chat_url')}")
        elif summary["webui_mirror"].get("status") != "disabled":
            log(f"Open-WebUI mirror status: {summary['webui_mirror']}")
        log(f"Summary: {summary_path}")
        return 0
    except Exception as exc:
        summary["status"] = "error"
        summary["errors"] = [str(exc)]
        mirror_state = finalize_open_webui_mirror(mirror_state, prompt, summary)
        summary["webui_mirror"] = _webui_public_state(mirror_state)
        write_summary(summary_path, summary)
        log(f"E2E FAILED: {exc}")
        if summary["webui_mirror"].get("status") == "mirrored":
            log(f"Open-WebUI chat mirrored: {summary['webui_mirror'].get('chat_url')}")
        elif summary["webui_mirror"].get("status") != "disabled":
            log(f"Open-WebUI mirror status: {summary['webui_mirror']}")
        log(f"Summary: {summary_path}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
