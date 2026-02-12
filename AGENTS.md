# AI Contributor Guide (AGENTS)

This file defines how any AI agent should work in this repository.

## Primary Objective

Extend, inspect, and patch the stack safely while preserving reproducibility and operability.

## Read First

1. [README.md](README.md)
2. [Vision](docs/01-vision.md)
3. [Architecture](docs/02-architecture.md)
4. [Operations Runbook](docs/07-operations.md)
5. [Environment Variables](docs/06-environment.md)

## Non-Negotiable Rules

- Use only official container images in Compose.
- Do not introduce `build:` images unless explicitly requested.
- Do not commit secrets or private LAN IPs.
- Keep `BIND_IP` configurable (never hardcode a developer-specific IP).
- Keep `persistence/n8n/backup/` out of commits.

## Execution Workflow For Agents

1. Inspect current runtime and compose files.
2. Apply minimal, focused changes.
3. Validate with real startup/log/health checks.
4. Update docs when behavior changes.
5. Provide migration/compatibility notes in PR.

## Validation Baseline

```bash
python start_services.py --profile gpu-nvidia --environment private
curl -s http://127.0.0.1:8100/health
podman ps --format '{{.Names}}\t{{.Image}}\t{{.Status}}'
```

(Use Docker equivalents if Docker runtime is selected.)

## Documentation Requirement

Any architecture, runtime, port, profile, or env change must be reflected in:
- `README.md`
- `docs/05-urls-and-ports.md` (if ports changed)
- `docs/06-environment.md` (if env changed)
- `docs/07-operations.md` (if operational flow changed)
