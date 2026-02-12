"""
title: Autonomous Software Fabric Pipe
author: Local AI Packaged
author_url: https://github.com/Nosmoht/local-ai-packaged
version: 0.2.0

Open WebUI Pipe that sends natural-language build requests to the autonomous fabric.
"""

from __future__ import annotations

import time
from typing import Awaitable, Callable, Optional

import requests
from pydantic import BaseModel, Field


def extract_event_info(event_emitter) -> tuple[Optional[str], Optional[str]]:
    if not event_emitter or not event_emitter.__closure__:
        return None, None
    for cell in event_emitter.__closure__:
        if isinstance(request_info := cell.cell_contents, dict):
            return request_info.get("chat_id"), request_info.get("message_id")
    return None, None


class Pipe:
    class Valves(BaseModel):
        fabric_api_url: str = Field(default="http://fabric-api:8100")
        orchestrator_url: str = Field(default="")
        use_cloud_reasoning: bool = Field(default=True)
        poll_interval_seconds: float = Field(default=1.5)
        timeout_seconds: int = Field(default=180)
        enable_status_indicator: bool = Field(default=True)

    def __init__(self):
        self.type = "pipe"
        self.id = "autonomous_fabric_pipe"
        self.name = "Autonomous Fabric"
        self.valves = self.Valves()
        self.pending_by_chat: dict[str, str] = {}

    async def emit_status(
        self,
        __event_emitter__: Callable[[dict], Awaitable[None]],
        level: str,
        message: str,
        done: bool,
    ):
        if __event_emitter__ and self.valves.enable_status_indicator:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "status": "complete" if done else "in_progress",
                        "level": level,
                        "description": message,
                        "done": done,
                    },
                }
            )

    def _post(self, path: str, payload: dict) -> dict:
        base = self.valves.fabric_api_url or self.valves.orchestrator_url
        resp = requests.post(f"{base}{path}", json=payload, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def _get(self, path: str) -> dict:
        base = self.valves.fabric_api_url or self.valves.orchestrator_url
        resp = requests.get(f"{base}{path}", timeout=30)
        resp.raise_for_status()
        return resp.json()

    def _parse_answers(self, text: str) -> dict[str, str]:
        # Expected format: target_platform=Desktop, visual_style=pixel, core_loop=...
        answers: dict[str, str] = {}
        parts = [p.strip() for p in text.split(",") if p.strip()]
        for part in parts:
            if "=" not in part:
                continue
            key, value = part.split("=", 1)
            key = key.strip()
            value = value.strip()
            if key in {"target_platform", "visual_style", "core_loop"} and value:
                answers[key] = value
        return answers

    def _wait_for_run(self, run_id: str) -> dict:
        deadline = time.time() + self.valves.timeout_seconds
        while time.time() < deadline:
            run = self._get(f"/v1/runs/{run_id}")
            status = run.get("status")
            if status in {"completed", "failed", "awaiting_approval"}:
                return run
            time.sleep(self.valves.poll_interval_seconds)
        return {"status": "failed", "error": "run timeout"}

    async def pipe(
        self,
        body: dict,
        __user__: Optional[dict] = None,
        __event_emitter__: Callable[[dict], Awaitable[None]] = None,
        __event_call__: Callable[[dict], Awaitable[dict]] = None,
    ) -> Optional[dict]:
        messages = body.get("messages", [])
        if not messages:
            return {"error": "No messages found in request"}

        user_text = messages[-1].get("content", "")
        chat_id, _ = extract_event_info(__event_emitter__)
        chat_key = chat_id or "default"

        await self.emit_status(__event_emitter__, "info", "Processing autonomous task", False)

        try:
            if chat_key in self.pending_by_chat:
                project_id = self.pending_by_chat[chat_key]
                answers = self._parse_answers(user_text)
                if not answers:
                    reply = (
                        "Bitte antworte im Format: "
                        "target_platform=Desktop, visual_style=pixel, core_loop=Erkunden..."
                    )
                    body["messages"].append({"role": "assistant", "content": reply})
                    await self.emit_status(__event_emitter__, "info", "Waiting for clarification answers", True)
                    return body

                project = self._post(f"/v1/projects/{project_id}/clarify", {"answers": answers})
            else:
                project = self._post("/v1/projects", {"request_text": user_text})

            if project.get("status") == "clarification_pending":
                self.pending_by_chat[chat_key] = project["project_id"]
                questions = project.get("questions") or []
                q_text = "\n".join(f"- {q}" for q in questions)
                reply = (
                    "Ich brauche noch Infos, bevor ich starte:\n"
                    f"{q_text}\n\n"
                    "Bitte antworte als key=value Paare, z. B.\n"
                    "target_platform=Desktop, visual_style=pixel, core_loop=Erkunden"
                )
                body["messages"].append({"role": "assistant", "content": reply})
                await self.emit_status(__event_emitter__, "info", "Clarification needed", True)
                return body

            self.pending_by_chat.pop(chat_key, None)
            run = self._post(
                f"/v1/projects/{project['project_id']}/run",
                {"use_cloud_reasoning": self.valves.use_cloud_reasoning},
            )
            run = self._wait_for_run(run["run_id"])

            if run.get("status") == "completed":
                artifacts = self._get(f"/v1/runs/{run['run_id']}/artifacts")
                reply = (
                    f"Run abgeschlossen.\n"
                    f"Project ID: {artifacts.get('project_id')}\n"
                    f"Output: {artifacts.get('output_dir_relative')}\n"
                    f"Demo: {artifacts.get('demo_instructions')}\n"
                    f"Tests:\n{artifacts.get('last_test_output', '')}"
                )
            elif run.get("status") == "awaiting_approval":
                reasons = run.get("approval_reason") or []
                reason_text = "\n".join(f"- {r}" for r in reasons)
                reply = (
                    "Der Run wartet auf Freigabe:\n"
                    f"{reason_text}\n"
                    f"Bitte via API freigeben: POST /v1/runs/{run['run_id']}/approve"
                )
            else:
                reply = f"Run fehlgeschlagen: {run.get('error', 'unknown error')}"

            body["messages"].append({"role": "assistant", "content": reply})
            await self.emit_status(__event_emitter__, "info", "Complete", True)
            return body

        except Exception as exc:
            await self.emit_status(__event_emitter__, "error", f"Fabric error: {exc}", True)
            return {"error": str(exc)}
