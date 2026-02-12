#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any


def http_json(method: str, url: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    data = None
    headers = {"content-type": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, method=method, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} {url}: {err_body}") from exc


def resolve_default_base_url() -> str:
    if os.getenv("FABRIC_BASE_URL"):
        return os.environ["FABRIC_BASE_URL"]
    if os.getenv("BIND_IP"):
        return f"http://{os.environ['BIND_IP']}:8100"
    if os.path.exists(".env"):
        try:
            with open(".env", "r", encoding="utf-8") as f:
                for raw in f:
                    line = raw.strip()
                    if not line or line.startswith("#"):
                        continue
                    if line.startswith("BIND_IP="):
                        value = line.split("=", 1)[1].strip()
                        if value:
                            return f"http://{value}:8100"
        except OSError:
            pass
    return "http://127.0.0.1:8100"


def ask_questions(base_url: str, project: dict[str, Any]) -> dict[str, Any]:
    while project.get("status") == "clarification_pending":
        questions = project.get("questions") or []
        if not questions:
            break

        print("\nRueckfragen:")
        answers: dict[str, str] = {}
        for q in questions:
            print(f"- {q}")
            answer = input("  Antwort: ").strip()
            if "zielplattform" in q.lower():
                answers["target_platform"] = answer
            elif "visuellen stil" in q.lower():
                answers["visual_style"] = answer
            elif "gameplay-loop" in q.lower() or "wichtigste gameplay-loop" in q.lower():
                answers["core_loop"] = answer

        project = http_json(
            "POST",
            f"{base_url}/v1/projects/{project['project_id']}/clarify",
            {"answers": answers},
        )
    return project


def run_project(base_url: str, project_id: str, use_cloud: bool) -> dict[str, Any]:
    run = http_json(
        "POST",
        f"{base_url}/v1/projects/{project_id}/run",
        {"use_cloud_reasoning": use_cloud},
    )

    while True:
        status = run.get("status")
        if status in {"queued", "running"}:
            time.sleep(1.0)
            run = http_json("GET", f"{base_url}/v1/runs/{run['run_id']}")
            continue

        if status == "awaiting_approval":
            print("\nFreigabe erforderlich:")
            reasons = run.get("approval_reason") or []
            for reason in reasons:
                print(f"- {reason}")
            yn = input("Diesen Schritt freigeben? [y/N]: ").strip().lower()
            if yn != "y":
                print("Run pausiert.")
                return run
            run = http_json("POST", f"{base_url}/v1/runs/{run['run_id']}/approve", {"note": "approved via fabric_chat"})
            continue

        return run

    return run


def main() -> int:
    parser = argparse.ArgumentParser(description="Submit a natural-language task to the autonomous software fabric")
    parser.add_argument("task", help="Task description in natural language")
    parser.add_argument("--base-url", default=resolve_default_base_url(), help="Fabric API base URL")
    parser.add_argument("--local-only", action="store_true", help="Disable cloud reasoning for this run")
    args = parser.parse_args()

    try:
        project = http_json("POST", f"{args.base_url}/v1/projects", {"request_text": args.task})
        print(f"Projekt angelegt: {project['project_id']}")

        project = ask_questions(args.base_url, project)
        if project.get("status") != "ready_to_run":
            print("Projekt ist noch nicht lauffaehig:")
            print(json.dumps(project, indent=2, ensure_ascii=False))
            return 1

        run = run_project(args.base_url, project["project_id"], use_cloud=not args.local_only)
        print(f"Run: {run['run_id']} -> Status: {run['status']}")

        if run.get("status") == "completed":
            report = http_json("GET", f"{args.base_url}/v1/runs/{run['run_id']}/artifacts")
            print("\nArtefaktbericht:")
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0

        print(json.dumps(run, indent=2, ensure_ascii=False))
        return 1

    except Exception as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
