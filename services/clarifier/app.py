from __future__ import annotations

import re
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="fabric-clarifier", version="0.1.0")

SPECS: dict[str, dict[str, Any]] = {}


class CreateSpecRequest(BaseModel):
    request_text: str = Field(min_length=3)


class SubmitAnswersRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


class SpecResponse(BaseModel):
    spec_id: str
    status: str
    spec: dict[str, Any]
    questions: list[str]


def infer_repo_clone_url(text: str) -> str | None:
    m = re.search(r"https://(?:github\.com|gitlab\.com)/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?", text)
    if not m:
        return None
    return m.group(0)


def infer_repo_provider(text: str, clone_url: str | None) -> str | None:
    t = text.lower()
    if "gitlab" in t:
        return "gitlab"
    if "github" in t:
        return "github"
    if clone_url:
        if "gitlab.com" in clone_url:
            return "gitlab"
        if "github.com" in clone_url:
            return "github"
    return None


def infer_repo_pr_requested(text: str, clone_url: str | None) -> bool:
    if not clone_url:
        return False
    t = text.lower()
    keywords = [
        "pull request",
        "open pr",
        "open a pr",
        "create pr",
        "create a pr",
        "erstelle pr",
        "pr erstellen",
        "merge request",
        "create merge request",
        "erstelle merge request",
    ]
    return any(k in t for k in keywords)


def infer_repo_base_branch(text: str) -> str:
    patterns = [
        r"against\s+`?([A-Za-z0-9._/-]+)`?",
        r"into\s+`?([A-Za-z0-9._/-]+)`?",
        r"base\s+branch\s+`?([A-Za-z0-9._/-]+)`?",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, flags=re.IGNORECASE)
        if m:
            raw = m.group(1).strip()
            cleaned = raw.strip("`'\".,;:!?()[]{}")
            if cleaned:
                return cleaned
    return "main"


def infer_project_type(text: str) -> str:
    t = text.lower()
    if any(k in t for k in ["spiel", "game", "rpg", "strategie", "platformer", "shooter"]):
        return "game"
    if any(k in t for k in ["web", "website", "api", "dashboard"]):
        return "web"
    return "software"


def infer_complexity(text: str) -> str:
    t = text.lower()
    if any(k in t for k in ["clone", "civ", "open world", "mmo", "fallout", "large", "komplex"]):
        return "large"
    if any(k in t for k in ["prototyp", "demo", "simple", "einfach", "taschenrechner"]):
        return "small"
    return "medium"


def build_questions(spec: dict[str, Any]) -> list[str]:
    questions: list[str] = []
    if not spec.get("target_platform"):
        questions.append("Auf welcher Zielplattform soll es laufen? (Desktop/Web/Mobile)")
    if not spec.get("visual_style") and spec.get("project_type") == "game":
        questions.append("Welchen visuellen Stil soll das Spiel haben? (pixel/realistisch/low-poly/etc)")
    if not spec.get("core_loop") and spec.get("project_type") == "game":
        questions.append("Was ist der wichtigste Gameplay-Loop in einem Satz?")
    if spec.get("repo_create_requested"):
        if not spec.get("repo_provider"):
            questions.append("Soll das Repo auf GitHub oder GitLab erstellt werden? (repo_provider)")
        if not spec.get("repo_name"):
            questions.append("Wie soll das Repository heißen? (repo_name)")
    return questions


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/specs", response_model=SpecResponse)
def create_spec(req: CreateSpecRequest) -> SpecResponse:
    spec_id = str(uuid4())
    clone_url = infer_repo_clone_url(req.request_text)
    repo_provider = infer_repo_provider(req.request_text, clone_url)
    repo_pr_requested = infer_repo_pr_requested(req.request_text, clone_url)
    repo_base_branch = infer_repo_base_branch(req.request_text)
    request_text_lower = req.request_text.lower()
    repo_create_requested = any(k in request_text_lower for k in ["create repo", "erstelle repo", "new repository", "neues repo"])
    spec = {
        "request_text": req.request_text,
        "project_type": infer_project_type(req.request_text),
        "complexity": infer_complexity(req.request_text),
        "target_platform": None,
        "visual_style": None,
        "core_loop": None,
        "repo_provider": repo_provider,
        "repo_name": None,
        "repo_visibility": "private",
        "repo_create_requested": repo_create_requested,
        "repo_clone_url": clone_url,
        "repo_remote_url": None,
        "repo_branch": None,
        "repo_base_branch": repo_base_branch,
        "repo_pr_requested": repo_pr_requested,
        "repo_pr_title": None,
        "repo_pr_body": None,
    }
    questions = build_questions(spec)
    status = "needs_clarification" if questions else "ready_for_plan"
    SPECS[spec_id] = spec
    return SpecResponse(spec_id=spec_id, status=status, spec=spec, questions=questions)


@app.post("/v1/specs/{spec_id}/answers", response_model=SpecResponse)
def submit_answers(spec_id: str, req: SubmitAnswersRequest) -> SpecResponse:
    spec = SPECS.get(spec_id)
    if spec is None:
        raise HTTPException(status_code=404, detail="spec not found")

    for key, value in req.answers.items():
        if key in {
            "target_platform",
            "visual_style",
            "core_loop",
            "repo_provider",
            "repo_name",
            "repo_visibility",
            "repo_clone_url",
            "repo_branch",
            "repo_base_branch",
            "repo_pr_title",
            "repo_pr_body",
            "repo_pr_requested",
        }:
            spec[key] = value

    questions = build_questions(spec)
    status = "needs_clarification" if questions else "ready_for_plan"
    return SpecResponse(spec_id=spec_id, status=status, spec=spec, questions=questions)
