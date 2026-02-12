# Operations Runbook

## Runtime Selection

`start_services.py` supports both Podman and Docker.

Priority order:
1. `CONTAINER_RUNTIME` env var (if set to `podman` or `docker`)
2. auto-detect `podman compose`
3. auto-detect `docker compose`

Example:
```bash
CONTAINER_RUNTIME=podman python start_services.py --profile gpu-nvidia --environment private
```

## Start Commands

### Standard
```bash
python start_services.py --profile cpu --environment private
```

### NVIDIA
```bash
python start_services.py --profile gpu-nvidia --environment private
```

### With OpenHands
```bash
python start_services.py --profile gpu-nvidia --environment private --with-openhands
```

If Supabase fails due stale DB credentials after secret rotation, startup can auto-recover by resetting Supabase volumes:
- `SUPABASE_RESET_ON_AUTH_ERROR=true` (default)
- `SUPABASE_START_TIMEOUT_SECONDS=75`
- `SUPABASE_HEALTH_TIMEOUT_SECONDS=150`
- In this recovery mode, the bind-mounted Supabase DB data path `supabase/docker/volumes/db/data` is also reset.

For rootless Podman runs, `start_services.py` also applies safe defaults when not explicitly set:
- `CADDY_HTTP_PORT=18080`
- `CADDY_HTTPS_PORT=18443`

For `--profile gpu-nvidia` with Podman, startup now runs a GPU CDI preflight:
- If preflight fails, startup fails hard (no automatic fallback to `cpu`).
- Startup also runs `ollama-pull-llama*`, which pulls every model listed in `OLLAMA_PULL_MODELS`.
- Invalid/non-existent entries in `OLLAMA_PULL_MODELS` are logged and skipped.

## Stop Commands

Podman:
```bash
podman compose -p localai -f docker-compose.yml -f docker-compose.override.private.yml down
```

Docker:
```bash
docker compose -p localai -f docker-compose.yml -f docker-compose.override.private.yml down
```

## Logs and Inspection

```bash
podman ps --format '{{.Names}}\t{{.Image}}\t{{.Status}}'
podman logs --tail 100 fabric-api
podman logs --tail 100 fabric-worker
```

Swap `podman` with `docker` if needed.

## Fresh Start (destructive)

Warning: this removes volumes/data.

```bash
podman compose -p localai -f docker-compose.yml -f docker-compose.override.private.yml down -v
```

If you use Docker, use `docker compose ... down -v`.

## Health Endpoints

- Fabric API health: `GET /health` on port `8100`
- OPA: `http://127.0.0.1:8181`
- Temporal HTTP/UI: `http://127.0.0.1:8233`

## Automatic Model Selection

`fabric-api` now performs a per-run model plan:
- Selects local vs cloud route from request complexity + cloud budget setting.
- Assigns step models (`model_name`) in run steps.
- Ensures required local Ollama models exist.
- Auto-pulls missing local models when `OLLAMA_AUTO_PULL=true`.

Separate from per-run planning, startup model preloading is controlled by `OLLAMA_PULL_MODELS`.

If auto-pull is disabled and a model is missing, run start returns `409`.

## GitHub/GitLab Repository Actions

Fabric now supports repository actions in worker steps:
- `repo_create`
- `repo_clone`
- `repo_branch_create`
- `repo_push`
- `repo_pr_create`

How they are triggered:
- `repo_clone` is automatically added when the request includes a GitHub/GitLab clone URL.
- `repo_create` is added when request intent indicates repo creation and required fields are provided (`repo_provider`, `repo_name`).
- `repo_branch_create` is added when repository context exists.
- `repo_push` is appended after build/test/publish when repository context exists.
- `repo_pr_create` is appended when the request asks for PR/MR creation and a clone URL is available.

Security behavior:
- OPA policy requires approval for `repo_create`, `repo_push`, and `repo_pr_create`.
- Credentials are read from environment variables on `fabric-worker`.

## End-to-End Validation

Run complete startup + readiness + mission execution + auto-approval + artifact validation:

```bash
make e2e-test
```

Pass custom options to the runner:

```bash
make e2e-test E2E_ARGS="--skip-start --no-use-cloud-reasoning --run-timeout-seconds 7200"
```

What it validates:
- stack startup through `start_services.py`
- Fabric API health
- Ollama pull completion (`make ollama-pull-state`)
- full autonomous run triggered via Fabric API
- approval hand-offs (auto-approved)
- branch push and PR artifact presence (`branch_name`, `commit_sha`, `pr_url`)
- optional mirror into Open WebUI chat list (`/api/v1/chats/new`)
- mirror chat is created at run start and updated as the run progresses

Runner output:
- JSON summary written to `artifacts/e2e/run-<timestamp>.json`
- includes `webui_mirror` status (`mirrored`, `skipped`, `failed`, `disabled`)

Open WebUI mirroring auth:
- preferred: set `OPEN_WEBUI_API_TOKEN`
- alternative: set `OPEN_WEBUI_EMAIL` and `OPEN_WEBUI_PASSWORD`
- optional: set `OPEN_WEBUI_MODEL` to control model selection shown in mirrored chats
- disable mirroring per run: `make e2e-test E2E_ARGS="--no-mirror-webui"`

## Open WebUI Integration

A function pipe file is provided:
- `autonomous_fabric_pipe.py`

Typical setup flow:
1. Open Open WebUI.
2. Import function from file.
3. Set `fabric_api_url` to `http://fabric-api:8100` (internal) or `http://<BIND_IP>:8100` from host clients.

## Upgrade Policy

When upgrading service versions:
1. Prefer pinned official tags.
2. Validate tag exists in registry.
3. Start and check logs/health.
4. Document migration risk in PR notes.

### Postgres 18 note (Langfuse DB)

The local stack now mounts Langfuse Postgres at `/var/lib/postgresql` (not `/var/lib/postgresql/data`) for Postgres 18 image compatibility.

## Backup and Data Notes

- Generated project outputs are under `autonomous_projects/`.
- Local bind-mounted data directories are now under `persistence/` (for example `persistence/n8n/backup/`, `persistence/neo4j/`, `persistence/searxng/`).
- n8n backup directory is intentionally git-ignored.
- Keep separate backups before destructive resets.
