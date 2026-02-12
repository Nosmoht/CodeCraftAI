from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel, Field

app = FastAPI(title="fabric-policy", version="0.1.0")


class PolicyRequest(BaseModel):
    action_type: str
    estimated_cost_usd: float = 0.0
    destructive: bool = False
    public_deploy: bool = False
    license_risk: bool = False


class PolicyResponse(BaseModel):
    risk_level: str
    requires_approval: bool
    reasons: list[str] = Field(default_factory=list)


def evaluate(req: PolicyRequest) -> PolicyResponse:
    reasons: list[str] = []

    if req.destructive:
        reasons.append("destructive action")
    if req.public_deploy:
        reasons.append("public deployment")
    if req.license_risk:
        reasons.append("potential licensing/IP risk")
    if req.estimated_cost_usd >= 10:
        reasons.append("high external spend")
    if req.action_type in {"secret_rotation", "prod_database_change"}:
        reasons.append("production-sensitive action")

    if reasons:
        return PolicyResponse(risk_level="high", requires_approval=True, reasons=reasons)

    if req.action_type in {"ci_run", "artifact_publish", "repo_write", "implement_code"}:
        return PolicyResponse(risk_level="low", requires_approval=False, reasons=[])

    return PolicyResponse(risk_level="medium", requires_approval=False, reasons=[])


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/policy/evaluate", response_model=PolicyResponse)
def evaluate_policy(req: PolicyRequest) -> PolicyResponse:
    return evaluate(req)
