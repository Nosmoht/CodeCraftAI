# Components and Rationale

This section explains why each component exists and what role it plays in the overall system.

## Orchestration and Policy

### Fabric API (`fabric-api`)
Purpose:
- User-facing orchestration entrypoint.
- Creates projects/runs and exposes run state/artifacts.

Why:
- Keeps client contract stable and isolates internal services.

### Fabric Worker (`fabric-worker`)
Purpose:
- Executes workflow steps.
- Applies policy checks before actions.

Why:
- Separates async execution from request/response API path.

### Temporal (`temporal`)
- Vendor: <https://temporal.io>
- Docs: <https://docs.temporal.io>

Purpose:
- Durable workflow engine for long-running, restart-safe execution.

Why:
- Better reliability model than in-memory/background loops.

### Open Policy Agent (`opa`)
- Vendor: <https://www.openpolicyagent.org>
- Docs: <https://www.openpolicyagent.org/docs/latest/>

Purpose:
- Central policy decision point for risk/approval gates.

Why:
- Makes governance explicit, testable, and auditable.

### LiteLLM (`litellm`)
- Vendor: <https://github.com/BerriAI/litellm>
- Docs: <https://docs.litellm.ai>

Purpose:
- Model gateway abstraction for local/cloud model routing.

Why:
- Avoids hard-coupling every service to provider-specific APIs.

### OpenHands (optional)
- Vendor: <https://github.com/All-Hands-AI/OpenHands>
- Docs: <https://docs.all-hands.dev>

Purpose:
- Agent runtime for autonomous coding loops (optional profile).

Why:
- Adds an extensible autonomous agent execution layer.

## AI Application Layer

### Open WebUI
- Vendor: <https://github.com/open-webui/open-webui>

Purpose:
- Main chat UI and integration point for custom functions/pipes.

Why:
- Practical user-facing control point for non-technical users.

### n8n
- Vendor: <https://n8n.io>
- Docs: <https://docs.n8n.io>

Purpose:
- Workflow automation and integrations.

Why:
- Strong ecosystem for external system connectivity.

### Flowise
- Vendor: <https://flowiseai.com>

Purpose:
- Low-code AI flow authoring.

Why:
- Speeds experimentation without custom code.

### Ollama
- Vendor: <https://ollama.com>
- Docker docs: <https://github.com/ollama/ollama/blob/main/docs/docker.md>

Purpose:
- Local LLM/embedding model serving.

Why:
- Low-latency local inference and data locality.

## Retrieval, Knowledge, and Data

### Qdrant
- Vendor: <https://qdrant.tech>

Purpose:
- Vector database for embeddings/RAG.

Why:
- High-performance vector retrieval.

### Neo4j
- Vendor: <https://neo4j.com>

Purpose:
- Graph storage for entity/relation-heavy tasks.

Why:
- Useful for graph reasoning and relationship queries.

### SearXNG
- Vendor: <https://searxng.org>

Purpose:
- Meta-search engine for web retrieval.

Why:
- Reduces dependency on a single search provider.

## Observability and Storage Stack

### Langfuse
- Vendor: <https://langfuse.com>

Purpose:
- LLM tracing/observability and evaluations.

Why:
- Gives visibility into prompts, responses, latency, and failures.

### PostgreSQL
- Vendor: <https://www.postgresql.org>

Purpose:
- Relational storage for services and metadata.

Why:
- Stable, widely supported transactional data store.

### Valkey (Redis-compatible)
- Vendor: <https://valkey.io>

Purpose:
- Queue/cache style workloads.

Why:
- Lightweight and compatible with redis tooling.

### ClickHouse
- Vendor: <https://clickhouse.com>

Purpose:
- Analytical storage for observability-heavy workloads.

Why:
- Fast columnar analytics at scale.

### MinIO
- Vendor: <https://min.io>

Purpose:
- S3-compatible object storage.

Why:
- Local object storage for artifacts and event/media payloads.

## Edge/Proxy and Platform

### Caddy
- Vendor: <https://caddyserver.com>

Purpose:
- TLS/reverse proxy routing in prod-like deployments.

Why:
- Simple automatic HTTPS model.

### Supabase Stack
- Vendor: <https://supabase.com>
- Self-hosting docs: <https://supabase.com/docs/guides/self-hosting/docker>

Purpose:
- Local backend platform services.

Why:
- Integrated database/auth/API/storage stack for rapid app backends.

## See Also

- [Architecture](02-architecture.md)
- [Environment Variables and Secret Generation](06-environment.md)
