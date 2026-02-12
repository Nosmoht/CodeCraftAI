# Architecture

## High-Level View

```text
User (Chat/UI)
   |
   v
Open WebUI / API Clients
   |
   v
fabric-api (FastAPI)
   |--- clarifier service (requirements extraction)
   |--- planner service   (execution plan generation)
   |
   v
Temporal Workflow Engine
   |
   v
fabric-worker
   |--- OPA policy decision checks
   |--- execution activities
   |--- artifact + test reporting
   |
   +--> LiteLLM gateway --> local/cloud model providers
   +--> optional OpenHands runtime

Data + Platform Services
- PostgreSQL, Valkey, ClickHouse, MinIO
- Langfuse observability
- Qdrant vector store
- Neo4j graph store
- n8n automation
- SearXNG search
```

## Realization of the Vision

### 1) Clarify before execution
`clarifier` converts user intent into a structured spec and asks for missing fields.

### 2) Plan before action
`planner` turns the spec into explicit steps with action type and estimated risk/cost hints.

### 3) Durable orchestration
Temporal runs workflows so state survives process restarts and long-running operations.

### 4) Guardrails
`fabric-worker` evaluates each step against OPA policy before execution.

### 5) Controlled execution
The worker executes allowed steps and pauses for approvals when policy requires it.

### 6) Traceability
Outputs, test results, and artifacts are persisted under `autonomous_projects/` and exposed via API.

## Network and Access Model

- Internal service-to-service traffic runs over the compose network.
- External access in private mode is mapped via `docker-compose.override.private.yml`.
- Bind address is controlled by `BIND_IP`.

## Compatibility Model

- Runtime: Podman or Docker.
- Startup orchestration: `start_services.py`.
- Optional profile: OpenHands with `--with-openhands`.

## Related Docs

- [Components and Rationale](03-components.md)
- [Quickstart](04-quickstart.md)
- [UI URLs and Ports](05-urls-and-ports.md)
