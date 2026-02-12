# Local AI Packaged + Autonomous Software Fabric

A local-first AI platform that combines workflow automation, model serving, retrieval, observability, and an autonomous software execution layer.

This repository is intended to be a practical base for:
- Running your own AI stack locally or on a private LAN.
- Taking requests over chat and turning them into executable software tasks.
- Enforcing policy/approval guardrails for autonomous actions.

## Documentation Map

Start here, then follow the docs in order:

1. [Vision](docs/01-vision.md)
2. [Architecture](docs/02-architecture.md)
3. [Components and Rationale](docs/03-components.md)
4. [Quickstart](docs/04-quickstart.md)
5. [UI URLs and Ports](docs/05-urls-and-ports.md)
6. [Environment Variables and Secret Generation](docs/06-environment.md)
7. [Operations Runbook](docs/07-operations.md)
8. [Troubleshooting](docs/08-troubleshooting.md)

## What You Get

- Core local AI services: n8n, Open WebUI, Ollama, Qdrant, Neo4j, SearXNG, Flowise.
- Observability and storage stack: Langfuse, PostgreSQL, Valkey, ClickHouse, MinIO.
- Autonomous fabric services: `fabric-api`, `fabric-worker`, `clarifier`, `planner`, `policy`, `temporal`, `opa`, `litellm`.
- Optional agent runtime profile: OpenHands (`--with-openhands`).
- Automatic model planning per run plus Ollama auto-pull for missing local models.
- Startup init pull of baseline Ollama models via `OLLAMA_PULL_MODELS` in `.env`.
- Optional GitHub/GitLab integration for autonomous `repo_create`, `repo_clone`, `repo_branch_create`, `repo_push`, and `repo_pr_create` actions.
- E2E runner can mirror execution summaries into Open WebUI chat list.

## Fastest Path (2-minute overview)

1. Copy env file and set required secrets:
   - `cp .env.example .env`
2. Start stack (GPU example):
   - `python start_services.py --profile gpu-nvidia --environment private`
3. Optional: include OpenHands profile:
   - `python start_services.py --profile gpu-nvidia --environment private --with-openhands`
4. Open UIs:
   - Open WebUI: `http://127.0.0.1:8080`
   - n8n: `http://127.0.0.1:5678`
   - Fabric API health: `http://127.0.0.1:8100/health`
5. Run full autonomous E2E chain:
   - `make e2e-test`

For complete instructions, use [Quickstart](docs/04-quickstart.md).

## Design Principles

- Local-first by default.
- Explicit policy gates for risky actions.
- Reproducible runtime (pinned container images where possible).
- Podman and Docker compatibility.
- Remote access controlled by `BIND_IP`.

## Upstream Component References

- n8n: <https://n8n.io>
- Open WebUI: <https://github.com/open-webui/open-webui>
- Ollama: <https://ollama.com>
- Qdrant: <https://qdrant.tech>
- Neo4j: <https://neo4j.com>
- SearXNG: <https://searxng.org>
- Langfuse: <https://langfuse.com>
- Supabase: <https://supabase.com>
- Temporal: <https://temporal.io>
- OPA: <https://www.openpolicyagent.org>
- LiteLLM: <https://github.com/BerriAI/litellm>
- OpenHands: <https://github.com/All-Hands-AI/OpenHands>

## Notes

- This repo uses only official container images in Compose.
- Do not commit private IPs or secrets.
- `persistence/n8n/backup/` is intentionally ignored by git.
