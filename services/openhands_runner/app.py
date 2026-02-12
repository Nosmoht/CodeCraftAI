from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="openhands-runner", version="0.1.0")


class RunRequest(BaseModel):
    task: str
    project_path: str


@app.get('/health')
def health() -> dict[str, str]:
    return {'status': 'ok'}


@app.post('/v1/run')
def run(req: RunRequest) -> dict[str, str]:
    # Placeholder adapter endpoint. Wire this to a real OpenHands runtime/API.
    return {
        'status': 'accepted',
        'detail': f"OpenHands adapter placeholder received task: {req.task[:120]}"
    }
